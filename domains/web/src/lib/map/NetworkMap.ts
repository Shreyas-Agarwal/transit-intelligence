/**
 * The map itself, in plain TypeScript (ADR 0013). No basemap and no outside
 * requests: the network is drawn on paper at real coordinates, over water and
 * borders from a committed file (ADR 0018).
 */
import * as maplibre from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import './map.css';
import type { FeatureCollection } from 'geojson';

import type { Diff, DiffSegment } from '../data/comparison';
import type { Meta } from '../data/network';
import { DelayLayer } from './DelayLayer';
import { ImpactLayer, type Pick } from './ImpactLayer';
import { placeLabels } from './labels';
import { VehicleLayer } from './VehicleLayer';
import { direction, laneOffsets, MODES, modeSlot, type Dot, type Line } from './weights';

maplibre.setWorkerUrl(workerUrl);

/** What can be switched off in every view. */
export interface Layers {
	water: boolean;
	border: boolean;
	labels: boolean;
}

export type Hover =
	| { kind: 'line'; line: Line }
	| { kind: 'station'; station: Dot }
	| { kind: 'change'; segment: DiffSegment }
	| null;

/** In the mode view a hairline would lose its colour, and lanes need air. */
const MODE_MIN_WIDTH = 1.4;
const LANE_GAP = 1;
const CLOSE_SCALE = 2.2;

/**
 * Drawn in this order, so what was removed stays visible on top. Ink is a line
 * that came or went, the accent one that changed; dashes and width tell them
 * apart without the colour.
 */
const DIFF_LAYERS = [
	{ state: 'same', width: 1, dash: null },
	{ state: 'retimed', width: 1.3, dash: [1, 1.6] },
	{ state: 'changed', width: 2.4, dash: null },
	{ state: 'added', width: 3.8, dash: null },
	{ state: 'removed', width: 2.2, dash: [2.6, 1.8] }
] as const;
const DIFF_IDS = DIFF_LAYERS.map((layer) => `diff-${layer.state}`);
const NETWORK_IDS = ['lines', 'direction', 'stations'];
const TRACK_IDS = ['tracks', 'route', 'route-stops'];

const empty: FeatureCollection = { type: 'FeatureCollection', features: [] };

function theme() {
	const style = getComputedStyle(document.documentElement);
	const value = (name: string) => style.getPropertyValue(name).trim();
	return {
		paper: value('--paper'),
		plate: value('--plate'),
		ink: value('--ink'),
		lake: value('--lake'),
		shore: value('--shore'),
		mid: value('--mid'),
		diff: {
			same: value('--w1'),
			retimed: value('--accent'),
			changed: value('--accent'),
			added: value('--ink'),
			removed: value('--ink')
		},
		lines: [0, 1, 2, 3].map((i) => value(`--w${i}`)),
		widths: [0, 1, 2, 3].map((i) => Number(value(`--sw${i}`))),
		modes: [...MODES, 'other'].map((mode) => [mode, value(`--m-${mode}`)] as const)
	};
}

/** A step expression choosing a value by line class. */
function byClass(values: (string | number)[]): maplibre.ExpressionSpecification {
	const [first, ...rest] = values;
	const steps = rest.flatMap((v, i) => [i + 1, v]);
	return ['step', ['get', 'class'], first, ...steps] as unknown as maplibre.ExpressionSpecification;
}

function kind(name: string): maplibre.ExpressionSpecification {
	return ['==', ['get', 'kind'], name];
}

export class NetworkMap {
	private map: maplibre.Map;
	private lines: Line[] = [];
	private dots: Dot[] = [];
	private labels: maplibre.Marker[] = [];
	private ready: Promise<void>;
	private loaded = false;
	private byMode = false;
	private shown: Layers = { water: true, border: true, labels: true };
	private badges: maplibre.Marker[] = [];
	private diff: Diff | null = null;
	private running = false;
	/** The picked line's stops, which are then the only places named. */
	private stops: { name: string; lon: number; lat: number }[] = [];
	private themeWatch = new MutationObserver(() => {
		if (this.loaded) this.redraw();
	});

	constructor(container: HTMLElement, region: Meta['region'], onHover: (hover: Hover) => void) {
		this.map = new maplibre.Map({
			container,
			style: {
				version: 8,
				sources: {
					// Absolute, because the worker that loads it has no page address to start from.
					context: {
						type: 'geojson',
						data: new URL('/context/context.geojson', location.href).href
					},
					lines: { type: 'geojson', data: empty },
					stations: { type: 'geojson', data: empty },
					diff: { type: 'geojson', data: empty },
					tracks: { type: 'geojson', data: empty },
					route: { type: 'geojson', data: empty },
					routeStops: { type: 'geojson', data: empty },
					follow: { type: 'geojson', data: empty },
					changedStops: { type: 'geojson', data: empty }
				},
				layers: [
					{ id: 'paper', type: 'background' },
					{ id: 'lakes', type: 'fill', source: 'context', filter: kind('lake') },
					{ id: 'rivers', type: 'line', source: 'context', filter: kind('river') },
					{ id: 'borders', type: 'line', source: 'context', filter: kind('border') },
					{ id: 'city', type: 'line', source: 'context', filter: kind('city') },
					{ id: 'lines', type: 'line', source: 'lines', layout: { 'line-cap': 'round' } },
					{
						id: 'direction',
						type: 'symbol',
						source: 'lines',
						// Where a link is long enough on screen to hold an arrow.
						minzoom: 11,
						filter: ['!=', ['get', 'direction'], 0],
						layout: {
							'symbol-placement': 'line',
							'symbol-spacing': 60,
							'icon-image': 'direction-arrow',
							'icon-size': 0.55,
							'icon-rotate': ['case', ['==', ['get', 'direction'], -1], 180, 0]
						}
					},
					{ id: 'stations', type: 'circle', source: 'stations' },
					{ id: 'tracks', type: 'line', source: 'tracks' },
					{ id: 'route', type: 'line', source: 'route', layout: { 'line-cap': 'round' } },
					{ id: 'follow', type: 'line', source: 'follow', layout: { 'line-cap': 'round' } },
					{ id: 'route-stops', type: 'circle', source: 'routeStops' },
					...DIFF_LAYERS.map(({ state, dash }) => ({
						id: `diff-${state}`,
						type: 'line' as const,
						source: 'diff',
						filter: ['==', ['get', 'state'], state] as maplibre.FilterSpecification,
						// Round caps would close the gaps of the dashes.
						layout: { 'line-cap': dash ? ('butt' as const) : ('round' as const) }
					})),
					{ id: 'changed-stops', type: 'circle', source: 'changedStops' }
				]
			},
			bounds: [
				[region.min_lon, region.min_lat],
				[region.max_lon, region.max_lat]
			],
			attributionControl: false,
			dragRotate: false,
			pitchWithRotate: false
		});
		this.map.touchZoomRotate.disableRotation();
		this.map.addControl(new maplibre.NavigationControl({ showCompass: false }), 'top-right');
		this.map.addControl(new maplibre.ScaleControl(), 'bottom-right');

		this.ready = new Promise((resolve) => this.map.once('load', () => resolve()));
		void this.ready.then(() => {
			this.loaded = true;
			this.redraw();
		});
		this.themeWatch.observe(document.documentElement, { attributeFilter: ['data-theme'] });

		this.map.on('mousemove', (event) => {
			if (!this.map.getLayer('lines') || this.running) return;
			const { x, y } = event.point;
			const hit = this.map.queryRenderedFeatures(
				[
					[x - 4, y - 4],
					[x + 4, y + 4]
				],
				{ layers: this.diff ? DIFF_IDS : ['stations', 'lines'] }
			);
			const feature = hit.find((f) => f.layer.id === 'stations') ?? hit[0];
			this.map.getCanvas().style.cursor = feature ? 'pointer' : '';
			if (!feature) return onHover(null);
			const index = feature.properties.index as number;
			if (this.diff) {
				const segment = this.diff.segments[index];
				return onHover(segment ? { kind: 'change', segment } : null);
			}
			const station = this.dots[index];
			const line = this.lines[index];
			if (feature.layer.id === 'stations') onHover(station ? { kind: 'station', station } : null);
			else onHover(line ? { kind: 'line', line } : null);
		});
		this.map.on('moveend', () => {
			this.drawLabels();
			this.drawBadges();
		});
	}

	async show(lines: Line[], dots: Dot[]): Promise<void> {
		await this.ready;
		this.lines = lines;
		this.dots = dots;
		this.drawLines();
		this.map.getSource<maplibre.GeoJSONSource>('stations')?.setData({
			type: 'FeatureCollection',
			features: dots.map((dot, index) => ({
				type: 'Feature',
				properties: { index, departures: dot.departures },
				geometry: { type: 'Point', coordinates: [dot.lon, dot.lat] }
			}))
		});
		this.drawLabels();
	}

	/** Draws a comparison in place of the network; `null` brings the network back. */
	async showDiff(diff: Diff | null): Promise<void> {
		await this.ready;
		const zoomTo = diff?.focus && diff.focus.join() !== this.diff?.focus?.join() && diff.focus;
		this.diff = diff;
		this.showLayers();
		this.map.getSource<maplibre.GeoJSONSource>('diff')?.setData({
			type: 'FeatureCollection',
			features: (diff?.segments ?? []).map((segment, index) => ({
				type: 'Feature',
				properties: { index, state: segment.state, lane: segment.lane },
				geometry: { type: 'LineString', coordinates: segment.coordinates }
			}))
		});
		this.map.getSource<maplibre.GeoJSONSource>('changedStops')?.setData({
			type: 'FeatureCollection',
			features: (diff?.stops ?? []).map((stop) => ({
				type: 'Feature',
				properties: { state: stop.state },
				geometry: { type: 'Point', coordinates: [stop.lon, stop.lat] }
			}))
		});
		if (zoomTo) {
			const bounds = new maplibre.LngLatBounds();
			zoomTo.forEach((point) => bounds.extend(point));
			this.map.fitBounds(bounds, { padding: 80, maxZoom: 13.5 });
		}
		this.drawLabels();
		this.drawBadges();
	}

	/** One vehicle's own trip in heavy ink; `null` removes it. */
	async follow(track: [number, number][][] | null): Promise<void> {
		await this.ready;
		this.map.getSource<maplibre.GeoJSONSource>('follow')?.setData({
			type: 'FeatureCollection',
			features: (track ?? []).map((coordinates) => ({
				type: 'Feature',
				properties: {},
				geometry: { type: 'LineString', coordinates }
			}))
		});
	}

	/** Keeps an element above a place while the map moves. */
	pin(element: HTMLElement): { move(lon: number, lat: number): void; remove(): void } {
		const marker = new maplibre.Marker({ element, anchor: 'bottom-left', offset: [18, -10] });
		let added = false;
		return {
			move: (lon, lat) => {
				marker.setLngLat([lon, lat]);
				if (!added) marker.addTo(this.map);
				added = true;
			},
			remove: () => void marker.remove()
		};
	}

	setLayers(layers: Layers): void {
		this.shown = { ...layers };
		if (!this.loaded) return;
		this.showContext();
		this.drawLabels();
	}

	/**
	 * The links the running vehicles use, in place of the weighted network;
	 * `route` is a picked line's, drawn stronger and zoomed to, with its `stops`.
	 * `null` ends it.
	 */
	async showTracks(
		tracks: [number, number][][] | null,
		route: [number, number][][] = [],
		stops: { name: string; lon: number; lat: number }[] = []
	) {
		await this.ready;
		this.running = tracks !== null;
		this.stops = stops;
		this.showLayers();
		const collection = (lines: [number, number][][]): FeatureCollection => ({
			type: 'FeatureCollection',
			features: lines.map((coordinates) => ({
				type: 'Feature',
				properties: {},
				geometry: { type: 'LineString', coordinates }
			}))
		});
		this.map.getSource<maplibre.GeoJSONSource>('tracks')?.setData(collection(tracks ?? []));
		this.map.getSource<maplibre.GeoJSONSource>('route')?.setData(collection(route));
		this.map.getSource<maplibre.GeoJSONSource>('routeStops')?.setData({
			type: 'FeatureCollection',
			features: stops.map((stop) => ({
				type: 'Feature',
				properties: {},
				geometry: { type: 'Point', coordinates: [stop.lon, stop.lat] }
			}))
		});
		this.drawLabels();
		if (route.length) {
			const bounds = new maplibre.LngLatBounds();
			route.flat().forEach((point) => bounds.extend(point));
			this.map.fitBounds(bounds, { padding: { top: 90, bottom: 170, left: 60, right: 60 } });
		}
	}

	/** A canvas for vehicles; `onPoint` reports which one is under the pointer. */
	vehicles(onPoint: (index: number | null) => void): VehicleLayer {
		const layer = new VehicleLayer(this.map);
		const move = (event: maplibre.MapMouseEvent) => {
			const found = layer.at(event.point.x, event.point.y);
			this.map.getCanvas().style.cursor = found === null ? '' : 'pointer';
			onPoint(found);
		};
		this.map.on('mousemove', move);
		const destroy = layer.destroy.bind(layer);
		layer.destroy = () => {
			this.map.off('mousemove', move);
			destroy();
		};
		return layer;
	}

	/** The analysis drawing; `onPick` reports a clicked station or link. */
	impact(onPick: (pick: Pick) => void): ImpactLayer {
		return new ImpactLayer(this.map, this.ready, onPick);
	}

	/** The delay drawing; `onPick` reports a clicked station. */
	delays(onPick: (station: number) => void): DelayLayer {
		return new DelayLayer(this.map, this.ready, onPick);
	}

	private showLayers(): void {
		const show = (ids: string[], visible: boolean) => {
			for (const id of ids) {
				this.map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none');
			}
		};
		show(NETWORK_IDS, !this.diff && !this.running);
		show(TRACK_IDS, this.running);
	}

	private showContext(): void {
		const { water, border } = this.shown;
		for (const [id, visible] of [
			['lakes', water],
			['rivers', water],
			['borders', border],
			['city', border]
		] as const) {
			this.map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none');
		}
	}

	/** Colour lines by mode and separate the modes that share a link. */
	setByMode(byMode: boolean): void {
		this.byMode = byMode;
		if (this.loaded) this.redraw();
	}

	destroy(): void {
		this.themeWatch.disconnect();
		this.map.remove();
	}

	private redraw(): void {
		this.applyTheme();
		this.showContext();
		this.drawLines();
	}

	private widths(): number[] {
		const { widths } = theme();
		return this.byMode ? widths.map((w) => Math.max(w, MODE_MIN_WIDTH)) : widths;
	}

	/** The arrowhead of a one-way or busier-one-way link, in ink, pointing along the line. */
	private drawArrow(colour: string): void {
		const size = 24;
		const canvas = document.createElement('canvas');
		canvas.width = canvas.height = size;
		const context = canvas.getContext('2d');
		if (!context) return;
		context.strokeStyle = colour;
		context.lineWidth = 4;
		context.lineCap = 'round';
		context.lineJoin = 'round';
		context.beginPath();
		context.moveTo(7, 4);
		context.lineTo(17, 12);
		context.lineTo(7, 20);
		context.stroke();
		if (this.map.hasImage('direction-arrow')) this.map.removeImage('direction-arrow');
		this.map.addImage('direction-arrow', context.getImageData(0, 0, size, size));
	}

	private drawLines(): void {
		const widths = this.widths();
		const offsets = this.byMode
			? laneOffsets(
					this.lines,
					this.lines.map((line) => widths[line.weightClass]!),
					LANE_GAP
				)
			: this.lines.map(() => 0);
		this.map.getSource<maplibre.GeoJSONSource>('lines')?.setData({
			type: 'FeatureCollection',
			features: this.lines.map((line, index) => ({
				type: 'Feature',
				properties: {
					index,
					class: line.weightClass,
					mode: modeSlot(line.mode),
					offset: offsets[index],
					direction: direction(line)
				},
				geometry: { type: 'LineString', coordinates: line.coordinates }
			}))
		});
	}

	private applyTheme(): void {
		const t = theme();
		this.drawArrow(t.ink);
		this.map.setPaintProperty('tracks', 'line-color', t.lines[0]!);
		this.map.setPaintProperty('tracks', 'line-width', 1);
		this.map.setPaintProperty('route', 'line-color', t.lines[2]!);
		this.map.setPaintProperty('route', 'line-width', 3);
		this.map.setPaintProperty('follow', 'line-color', t.ink);
		this.map.setPaintProperty('follow', 'line-width', 3.5);
		this.map.setPaintProperty('route-stops', 'circle-radius', 3);
		this.map.setPaintProperty('route-stops', 'circle-color', t.plate);
		this.map.setPaintProperty('route-stops', 'circle-stroke-color', t.ink);
		this.map.setPaintProperty('route-stops', 'circle-stroke-width', 1.2);
		const widths = this.widths();
		const colour = this.byMode
			? ([
					'match',
					['get', 'mode'],
					...t.modes.slice(0, -1).flat(),
					t.modes.at(-1)![1]
				] as unknown as maplibre.ExpressionSpecification)
			: byClass(t.lines);
		this.map.setPaintProperty('paper', 'background-color', t.paper);
		this.map.setPaintProperty('lakes', 'fill-color', t.lake);
		// A stronger edge keeps a pale lake visible against the paper.
		this.map.setPaintProperty('lakes', 'fill-outline-color', t.shore);
		this.map.setPaintProperty('rivers', 'line-color', t.shore);
		this.map.setPaintProperty('rivers', 'line-width', [
			'interpolate',
			['linear'],
			['zoom'],
			8,
			1,
			14,
			5
		]);
		this.map.setPaintProperty('borders', 'line-color', t.mid);
		this.map.setPaintProperty('borders', 'line-width', 1.2);
		this.map.setPaintProperty('borders', 'line-dasharray', [5, 3]);
		this.map.setPaintProperty('city', 'line-color', t.mid);
		this.map.setPaintProperty('city', 'line-width', 1);
		this.map.setPaintProperty('city', 'line-dasharray', [1, 3]);
		this.map.setPaintProperty('lines', 'line-color', colour);
		this.map.setPaintProperty('lines', 'line-offset', [
			'interpolate',
			['linear'],
			['zoom'],
			10,
			['get', 'offset'],
			14,
			['*', ['get', 'offset'], CLOSE_SCALE]
		]);
		// Thinner when the whole region is in view, heavier up close.
		this.map.setPaintProperty('lines', 'line-width', [
			'interpolate',
			['linear'],
			['zoom'],
			10,
			byClass(widths),
			14,
			byClass(widths.map((w) => w * CLOSE_SCALE))
		]);
		for (const { state, width, dash } of DIFF_LAYERS) {
			const id = `diff-${state}`;
			if (dash) this.map.setPaintProperty(id, 'line-dasharray', [...dash]);
			this.map.setPaintProperty(id, 'line-color', t.diff[state]);
			this.map.setPaintProperty(id, 'line-offset', [
				'interpolate',
				['linear'],
				['zoom'],
				10,
				['*', ['get', 'lane'], 3],
				14,
				['*', ['get', 'lane'], 3 * CLOSE_SCALE]
			]);
			this.map.setPaintProperty(id, 'line-width', [
				'interpolate',
				['linear'],
				['zoom'],
				10,
				width,
				14,
				width * CLOSE_SCALE
			]);
		}
		this.map.setPaintProperty('changed-stops', 'circle-radius', 5);
		this.map.setPaintProperty('changed-stops', 'circle-color', [
			'match',
			['get', 'state'],
			'added',
			t.ink,
			t.plate
		]);
		this.map.setPaintProperty('changed-stops', 'circle-stroke-color', [
			'match',
			['get', 'state'],
			'added',
			t.plate,
			t.ink
		]);
		this.map.setPaintProperty('changed-stops', 'circle-stroke-width', 2);
		this.map.setPaintProperty('stations', 'circle-color', t.plate);
		this.map.setPaintProperty('stations', 'circle-stroke-color', t.ink);
		// Nothing at country scale, where thousands of stations would hide the lines under them;
		// they come in as the map is zoomed to a region, and grow towards a street.
		this.map.setPaintProperty('stations', 'circle-radius', [
			'interpolate',
			['linear'],
			['zoom'],
			7,
			0,
			9,
			['interpolate', ['linear'], ['get', 'departures'], 0, 0.5, 60, 2.5],
			10,
			['interpolate', ['linear'], ['get', 'departures'], 0, 0.8, 60, 3.5],
			14,
			['interpolate', ['linear'], ['get', 'departures'], 0, 3, 60, 8]
		]);
		this.map.setPaintProperty('stations', 'circle-stroke-width', [
			'interpolate',
			['linear'],
			['zoom'],
			7,
			0,
			9,
			0.3,
			10,
			0.6,
			14,
			1.6
		]);
	}

	private drawBadges(): void {
		this.badges.forEach((badge) => badge.remove());
		const { clientWidth, clientHeight } = this.map.getContainer();
		const placed = placeLabels(
			(this.diff?.badges ?? []).map((b) => ({
				...b,
				name: b.line,
				...this.map.project([b.lon, b.lat])
			})),
			clientWidth,
			clientHeight,
			40,
			{ x: 40, y: 22 }
		);
		this.badges = placed.map((badge) => {
			const element = document.createElement('div');
			element.className = `line-badge ${badge.state}`;
			element.textContent = badge.name;
			return new maplibre.Marker({ element }).setLngLat([badge.lon, badge.lat]).addTo(this.map);
		});
	}

	private drawLabels(): void {
		this.labels.forEach((label) => label.remove());
		if (!this.shown.labels) return;
		const { clientWidth, clientHeight } = this.map.getContainer();
		const named: { name: string; lon: number; lat: number }[] = this.diff
			? this.diff.stops
			: this.stops.length
				? this.stops
				: this.dots;
		const placed = placeLabels(
			named.map((place) => ({ ...place, ...this.map.project([place.lon, place.lat]) })),
			clientWidth,
			clientHeight
		);
		this.labels = placed.map((dot) => {
			const element = document.createElement('div');
			element.className = 'station-label';
			element.textContent = dot.name;
			return new maplibre.Marker({ element, anchor: 'bottom-left', offset: [5, -3] })
				.setLngLat([dot.lon, dot.lat])
				.addTo(this.map);
		});
	}
}
