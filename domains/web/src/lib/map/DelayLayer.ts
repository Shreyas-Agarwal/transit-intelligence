/**
 * A delay on the map: where the vehicle is held, the stretches that run late and
 * the lateness arriving at each station, by circle size. A line's colour and
 * dash say how far its delay is from the held vehicle.
 */
import * as maplibre from 'maplibre-gl';
import type { Feature, FeatureCollection, Geometry } from 'geojson';

import type { Level } from '../delays/summary';
import { placeLabels } from './labels';

type Coords = [number, number][];

export interface Point {
	lon: number;
	lat: number;
}

/** A stretch between two stations, of a trip at that remove from the held one. */
export interface DelayLine {
	coordinates: Coords;
	level: Level;
}

/** Per level: the line's dash, and its shift so that shared streets show each. */
const LINES: { level: Level; dash?: number[]; offset: number }[] = [
	{ level: 3, dash: [0.1, 1.8], offset: 8 },
	{ level: 2, dash: [2, 1.2], offset: -4 },
	{ level: 1, offset: 4 },
	{ level: 0, offset: 0 }
];

export interface DelayDrawing {
	/** The network underneath. */
	base: Coords[];
	/** Stations that can be picked. */
	stations: (Point & { station: number })[];
	late: DelayLine[];
	/** The whole way of every trip held up, late or not. */
	routes: DelayLine[];
	/** Lateness arriving, in minutes. */
	circles: (Point & { station: number; minutes: number })[];
	held: Point | null;
	/** The most important first: a name that would cover an earlier one is left out. */
	labels: (Point & { name: string })[];
}

export const NO_DELAY: DelayDrawing = {
	base: [],
	stations: [],
	late: [],
	routes: [],
	circles: [],
	held: null,
	labels: []
};

const SOURCES = ['base', 'routes', 'late', 'stations', 'circles', 'held'] as const;

const collection = (features: Feature[]): FeatureCollection => ({
	type: 'FeatureCollection',
	features
});
const feature = (geometry: Geometry, properties: Record<string, unknown> = {}): Feature => ({
	type: 'Feature',
	properties,
	geometry
});
const line = (coordinates: Coords, properties?: Record<string, unknown>) =>
	feature({ type: 'LineString', coordinates }, properties);
const point = ({ lon, lat }: Point, properties?: Record<string, unknown>) =>
	feature({ type: 'Point', coordinates: [lon, lat] }, properties);

function theme() {
	const style = getComputedStyle(document.documentElement);
	const value = (name: string) => style.getPropertyValue(name).trim();
	return {
		paper: value('--paper'),
		ink: value('--ink'),
		levels: [value('--ink'), value('--delay1'), value('--delay2'), value('--delay3')],
		w: value('--w1')
	};
}

export class DelayLayer {
	private drawing: DelayDrawing = NO_DELAY;
	private labels: maplibre.Marker[] = [];
	private added = false;
	private destroyed = false;
	private themeWatch = new MutationObserver(() => this.paint());

	constructor(
		private map: maplibre.Map,
		ready: Promise<void>,
		onPick: (station: number) => void
	) {
		void ready.then(() => {
			if (this.destroyed) return;
			this.add();
			this.draw(this.drawing);
			this.map.on('moveend', () => this.drawLabels());
			this.map.on('click', (event) => {
				const found = this.at(event.point);
				if (found !== null) onPick(found);
			});
			this.map.on('mousemove', (event) => {
				this.map.getCanvas().style.cursor = this.at(event.point) === null ? '' : 'pointer';
			});
		});
		this.themeWatch.observe(document.documentElement, { attributeFilter: ['data-theme'] });
	}

	draw(drawing: DelayDrawing): void {
		const before = this.drawing;
		this.drawing = drawing;
		if (!this.added) return;
		const set = (name: (typeof SOURCES)[number], features: Feature[]) =>
			this.map.getSource<maplibre.GeoJSONSource>(`delay-${name}`)?.setData(collection(features));
		// The network is large and does not change while a delay plays.
		if (drawing.base !== before.base || !drawing.base.length) {
			set(
				'base',
				drawing.base.map((b) => line(b))
			);
		}
		set(
			'stations',
			drawing.stations.map((s) => point(s, { station: s.station }))
		);
		for (const name of ['routes', 'late'] as const) {
			set(
				name,
				drawing[name].map((l) => line(l.coordinates, { level: l.level }))
			);
		}
		set(
			'circles',
			drawing.circles.map((c) => point(c, { station: c.station, root: Math.sqrt(c.minutes) }))
		);
		set('held', drawing.held ? [point(drawing.held)] : []);
		this.drawLabels();
	}

	/** Brings the places into view. */
	focus(places: Point[], padding = 90): void {
		if (!places.length) return;
		const bounds = new maplibre.LngLatBounds();
		places.forEach((p) => bounds.extend([p.lon, p.lat]));
		this.map.fitBounds(bounds, { padding, maxZoom: 13.5 });
	}

	destroy(): void {
		this.destroyed = true;
		this.themeWatch.disconnect();
		this.labels.forEach((label) => label.remove());
	}

	private at({ x, y }: { x: number; y: number }): number | null {
		const found = this.map.queryRenderedFeatures(
			[
				[x - 5, y - 5],
				[x + 5, y + 5]
			],
			{ layers: ['delay-circles', 'delay-stations'] }
		)[0];
		return found ? (found.properties.station as number) : null;
	}

	private add(): void {
		for (const name of SOURCES) {
			this.map.addSource(`delay-${name}`, { type: 'geojson', data: collection([]) });
		}
		this.map.addLayer({
			id: 'delay-base',
			type: 'line',
			source: 'delay-base',
			paint: { 'line-width': 1 }
		});
		// Routes under the late stretches, and the nearer level on top.
		for (const name of ['routes', 'late'] as const) {
			for (const { level, dash, offset } of LINES) {
				const width = name === 'routes' ? 2 : level === 0 ? 6 : 3.5;
				this.map.addLayer({
					id: `delay-${name}-${level}`,
					type: 'line',
					source: `delay-${name}`,
					filter: ['==', ['get', 'level'], level],
					layout: { 'line-cap': dash?.[0] === 2 ? 'butt' : 'round' },
					paint: {
						'line-width': width,
						'line-offset': offset,
						...(dash && { 'line-dasharray': dash })
					}
				});
			}
		}
		for (const name of ['stations', 'circles'] as const) {
			this.map.addLayer({ id: `delay-${name}`, type: 'circle', source: `delay-${name}` });
		}
		this.images();
		this.map.addLayer({
			id: 'delay-held',
			type: 'symbol',
			source: 'delay-held',
			layout: {
				'icon-image': 'delay-held',
				'icon-allow-overlap': true,
				'icon-ignore-placement': true
			}
		});
		this.added = true;
		this.paint();
	}

	/** A square with a pause sign. */
	private images(): void {
		const { paper, ink } = theme();
		const size = 22;
		const canvas = document.createElement('canvas');
		canvas.width = canvas.height = size * 2;
		const g = canvas.getContext('2d')!;
		g.scale(2, 2);
		g.fillStyle = ink;
		g.fillRect(0, 0, size, size);
		g.fillStyle = paper;
		g.fillRect(6, 5, 3.5, 12);
		g.fillRect(12.5, 5, 3.5, 12);
		const data = g.getImageData(0, 0, size * 2, size * 2);
		if (this.map.hasImage('delay-held')) this.map.updateImage('delay-held', data);
		else this.map.addImage('delay-held', data, { pixelRatio: 2 });
	}

	private paint(): void {
		if (!this.added) return;
		const t = theme();
		this.images();
		this.map.setPaintProperty('delay-base', 'line-color', t.w);
		this.map.setPaintProperty('delay-base', 'line-opacity', 0.55);
		for (const { level } of LINES) {
			this.map.setPaintProperty(`delay-routes-${level}`, 'line-color', t.levels[level]);
			this.map.setPaintProperty(`delay-routes-${level}`, 'line-opacity', 0.85);
			this.map.setPaintProperty(`delay-late-${level}`, 'line-color', t.levels[level]);
		}
		// Only there to be clicked.
		this.map.setPaintProperty('delay-stations', 'circle-radius', 5);
		this.map.setPaintProperty('delay-stations', 'circle-opacity', 0);
		const radius = (scale: number): maplibre.ExpressionSpecification => [
			'*',
			scale,
			['+', 3, ['*', 2.2, ['get', 'root']]]
		];
		this.map.setPaintProperty('delay-circles', 'circle-radius', [
			'interpolate',
			['linear'],
			['zoom'],
			10,
			radius(0.6),
			13,
			radius(1.2)
		]);
		this.map.setPaintProperty('delay-circles', 'circle-color', t.ink);
		this.map.setPaintProperty('delay-circles', 'circle-opacity', 0.08);
		this.map.setPaintProperty('delay-circles', 'circle-stroke-color', t.ink);
		this.map.setPaintProperty('delay-circles', 'circle-stroke-width', 1);
	}

	private drawLabels(): void {
		this.labels.forEach((label) => label.remove());
		const { clientWidth, clientHeight } = this.map.getContainer();
		const placed = placeLabels(
			this.drawing.labels.map((place) => ({
				...place,
				...this.map.project([place.lon, place.lat])
			})),
			clientWidth,
			clientHeight
		);
		this.labels = placed.map((place) => {
			const element = document.createElement('div');
			element.className = 'station-label';
			element.textContent = place.name;
			return new maplibre.Marker({ element, anchor: 'bottom-left', offset: [12, -5] })
				.setLngLat([place.lon, place.lat])
				.addTo(this.map);
		});
	}
}
