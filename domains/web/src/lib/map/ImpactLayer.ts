/**
 * The analysis drawing on the map: what runs, what a closure cuts off and what
 * stands in for it. Closed, cut off, single point of failure and shuttle differ
 * in shape and dash, not only in colour.
 */
import * as maplibre from 'maplibre-gl';
import type { Feature, FeatureCollection, Geometry } from 'geojson';

import { placeLabels } from './labels';

type Coords = [number, number][];

export interface Spot {
	key: number;
	lon: number;
	lat: number;
}

export interface Drawing {
	/** Every running link, which can be picked. */
	base: { source: number; target: number; coordinates: Coords }[];
	/** Links that are the only way across. */
	bridges: Coords[];
	/** Links lost with what closed. */
	lost: Coords[];
	shuttles: Coords[];
	/** Stations that can be picked. */
	stations: Spot[];
	/** Single points of failure; `size` is the stations each cuts off. */
	diamonds: (Spot & { size: number })[];
	cutOff: Spot[];
	closed: Spot[];
	labels: { name: string; lon: number; lat: number }[];
}

export const EMPTY_DRAWING: Drawing = {
	base: [],
	bridges: [],
	lost: [],
	shuttles: [],
	stations: [],
	diamonds: [],
	cutOff: [],
	closed: [],
	labels: []
};

export type Pick = { station: number } | { link: [number, number] };

const SOURCES = [
	'base',
	'bridges',
	'lost',
	'shuttles',
	'stations',
	'diamonds',
	'cutOff',
	'closed'
] as const;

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
const point = ({ lon, lat }: Spot, properties?: Record<string, unknown>) =>
	feature({ type: 'Point', coordinates: [lon, lat] }, properties);

function theme() {
	const style = getComputedStyle(document.documentElement);
	const value = (name: string) => style.getPropertyValue(name).trim();
	return {
		paper: value('--paper'),
		ink: value('--ink'),
		accent: value('--accent'),
		w: value('--w1')
	};
}

/** An icon drawn on a canvas, at twice the size it shows. */
function icon(size: number, draw: (g: CanvasRenderingContext2D, size: number) => void): ImageData {
	const canvas = document.createElement('canvas');
	canvas.width = canvas.height = size * 2;
	const g = canvas.getContext('2d')!;
	g.scale(2, 2);
	draw(g, size);
	return g.getImageData(0, 0, size * 2, size * 2);
}

export class ImpactLayer {
	private drawing: Drawing = EMPTY_DRAWING;
	private labels: maplibre.Marker[] = [];
	private added = false;
	private destroyed = false;
	private themeWatch = new MutationObserver(() => this.paint());

	constructor(
		private map: maplibre.Map,
		ready: Promise<void>,
		onPick: (pick: Pick) => void
	) {
		void ready.then(() => {
			if (this.destroyed) return;
			this.add();
			this.draw(this.drawing);
			this.map.on('moveend', () => this.drawLabels());
			this.map.on('click', (event) => {
				const found = this.at(event.point);
				if (found) onPick(found);
			});
			this.map.on('mousemove', (event) => {
				this.map.getCanvas().style.cursor = this.at(event.point) ? 'pointer' : '';
			});
		});
		this.themeWatch.observe(document.documentElement, { attributeFilter: ['data-theme'] });
	}

	draw(drawing: Drawing): void {
		this.drawing = drawing;
		if (!this.added) return;
		const set = (name: (typeof SOURCES)[number], features: Feature[]) =>
			this.map.getSource<maplibre.GeoJSONSource>(`impact-${name}`)?.setData(collection(features));
		set(
			'base',
			drawing.base.map((l) => line(l.coordinates, { source: l.source, target: l.target }))
		);
		set(
			'bridges',
			drawing.bridges.map((c) => line(c))
		);
		set(
			'lost',
			drawing.lost.map((c) => line(c))
		);
		set(
			'shuttles',
			drawing.shuttles.map((c) => line(c))
		);
		set(
			'stations',
			drawing.stations.map((s) => point(s, { key: s.key }))
		);
		set(
			'diamonds',
			drawing.diamonds.map((s) => point(s, { key: s.key, size: s.size }))
		);
		set(
			'cutOff',
			drawing.cutOff.map((s) => point(s, { key: s.key }))
		);
		set(
			'closed',
			drawing.closed.map((s) => point(s, { key: s.key }))
		);
		this.drawLabels();
	}

	/** Brings the places into view. */
	focus(places: { lon: number; lat: number }[], padding = 120): void {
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

	private at({ x, y }: { x: number; y: number }): Pick | null {
		const layers = ['impact-closed', 'impact-diamonds', 'impact-cutOff', 'impact-stations'];
		const box: [maplibre.PointLike, maplibre.PointLike] = [
			[x - 4, y - 4],
			[x + 4, y + 4]
		];
		const station = this.map.queryRenderedFeatures(box, { layers })[0];
		if (station) return { station: station.properties.key as number };
		const link = this.map.queryRenderedFeatures(box, { layers: ['impact-base'] })[0];
		if (!link) return null;
		return { link: [link.properties.source as number, link.properties.target as number] };
	}

	private add(): void {
		for (const name of SOURCES) {
			this.map.addSource(`impact-${name}`, { type: 'geojson', data: collection([]) });
		}
		const lines = (id: string, source: string, width: number, dash?: number[]) =>
			this.map.addLayer({
				id,
				type: 'line',
				source,
				layout: { 'line-cap': dash ? 'butt' : 'round' },
				paint: { 'line-width': width, ...(dash && { 'line-dasharray': dash }) }
			});
		lines('impact-base', 'impact-base', 1);
		lines('impact-bridges', 'impact-bridges', 2.6);
		lines('impact-lost', 'impact-lost', 2.4, [2.2, 1.8]);
		// A shuttle is a double line: ink with paper down the middle.
		lines('impact-shuttles', 'impact-shuttles', 7);
		lines('impact-shuttles-gap', 'impact-shuttles', 3);
		this.map.addLayer({ id: 'impact-stations', type: 'circle', source: 'impact-stations' });
		this.map.addLayer({ id: 'impact-cutOff', type: 'circle', source: 'impact-cutOff' });
		this.images();
		const symbols = (
			name: 'diamonds' | 'closed',
			size: maplibre.ExpressionSpecification | number
		) =>
			this.map.addLayer({
				id: `impact-${name}`,
				type: 'symbol',
				source: `impact-${name}`,
				layout: {
					'icon-image': `impact-${name}`,
					'icon-size': size,
					'icon-allow-overlap': true,
					'icon-ignore-placement': true
				}
			});
		symbols('diamonds', ['interpolate', ['linear'], ['get', 'size'], 1, 0.55, 8, 1.1]);
		symbols('closed', 1);
		this.added = true;
		this.paint();
	}

	private images(): void {
		const { paper, ink, accent } = theme();
		const set = (name: string, data: ImageData) => {
			if (this.map.hasImage(name)) this.map.updateImage(name, data);
			else this.map.addImage(name, data, { pixelRatio: 2 });
		};
		set(
			'impact-diamonds',
			icon(14, (g, s) => {
				g.beginPath();
				g.moveTo(s / 2, 1);
				g.lineTo(s - 1, s / 2);
				g.lineTo(s / 2, s - 1);
				g.lineTo(1, s / 2);
				g.closePath();
				g.fillStyle = ink;
				g.strokeStyle = paper;
				g.fill();
				g.stroke();
			})
		);
		set(
			'impact-closed',
			icon(20, (g, s) => {
				g.fillStyle = accent;
				g.fillRect(0, 0, s, s);
				g.strokeStyle = '#0a0a0a';
				g.lineWidth = 2.4;
				g.beginPath();
				g.moveTo(5, 5);
				g.lineTo(s - 5, s - 5);
				g.moveTo(s - 5, 5);
				g.lineTo(5, s - 5);
				g.stroke();
			})
		);
	}

	private paint(): void {
		if (!this.added) return;
		const t = theme();
		this.images();
		const colour = (id: string, value: string) =>
			this.map.setPaintProperty(id, 'line-color', value);
		colour('impact-base', t.w);
		colour('impact-bridges', t.ink);
		colour('impact-lost', t.accent);
		colour('impact-shuttles', t.ink);
		colour('impact-shuttles-gap', t.paper);
		this.map.setPaintProperty('impact-stations', 'circle-radius', [
			'interpolate',
			['linear'],
			['zoom'],
			10,
			1.4,
			14,
			5
		]);
		this.map.setPaintProperty('impact-stations', 'circle-color', t.ink);
		this.map.setPaintProperty('impact-cutOff', 'circle-radius', 4.5);
		this.map.setPaintProperty('impact-cutOff', 'circle-color', t.paper);
		this.map.setPaintProperty('impact-cutOff', 'circle-stroke-color', t.accent);
		this.map.setPaintProperty('impact-cutOff', 'circle-stroke-width', 2);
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
			return new maplibre.Marker({ element, anchor: 'bottom-left', offset: [9, -7] })
				.setLngLat([place.lon, place.lat])
				.addTo(this.map);
		});
	}
}
