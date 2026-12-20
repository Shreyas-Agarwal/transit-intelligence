/**
 * The Access map: H3 hexagons coloured by a measure, and, for a picked station, the places it
 * reaches. Plain TypeScript like the other maps (ADR 0013); no basemap, the context file draws
 * the lakes and the border (ADR 0018).
 */
import * as maplibre from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import './map.css';
import type { Feature, FeatureCollection, Point, Polygon } from 'geojson';

import type { Hexagons, Reached } from '../access/data';
import { ramp, timeClass } from '../access/view';

maplibre.setWorkerUrl(workerUrl);

const empty: FeatureCollection = { type: 'FeatureCollection', features: [] };
const SWITZERLAND: [[number, number], [number, number]] = [
	[5.9, 45.75],
	[10.6, 47.85]
];
/** Radius in pixels of the places a picked station reaches, by travel time class. */
const RADII = [3.4, 2.7, 2.1];

const kind = (name: string): maplibre.FilterSpecification => ['==', ['get', 'kind'], name];

export interface HexInfo {
	index: number;
	lon: number;
	lat: number;
}

export class AccessMap {
	readonly map: maplibre.Map;
	private loaded = false;
	/** A picked station's reach is on the map, so the hexagons step back. */
	private picked = false;
	private palette: () => readonly string[] = ramp;
	private themeWatch = new MutationObserver(() => this.paint());

	constructor(
		container: HTMLElement,
		handlers: {
			onClick: (lon: number, lat: number, zoom: number) => void;
			onHover: (cell: number | null) => void;
		}
	) {
		this.map = new maplibre.Map({
			container,
			style: {
				version: 8,
				sources: {
					context: {
						type: 'geojson',
						data: new URL('/context/context.geojson', location.href).href
					},
					hexes: { type: 'geojson', data: empty },
					reached: { type: 'geojson', data: empty },
					origin: { type: 'geojson', data: empty }
				},
				layers: [
					{ id: 'paper', type: 'background' },
					{ id: 'hexes', type: 'fill', source: 'hexes' },
					{ id: 'hex-edge', type: 'line', source: 'hexes' },
					{ id: 'lakes', type: 'fill', source: 'context', filter: kind('lake') },
					{ id: 'borders', type: 'line', source: 'context', filter: kind('border') },
					{ id: 'reached', type: 'circle', source: 'reached' },
					{ id: 'origin-ring', type: 'circle', source: 'origin' },
					{ id: 'origin', type: 'circle', source: 'origin' }
				]
			},
			bounds: SWITZERLAND,
			fitBoundsOptions: { padding: 24 },
			attributionControl: false,
			dragRotate: false,
			pitchWithRotate: false
		});
		this.map.addControl(new maplibre.NavigationControl({ showCompass: false }), 'top-right');
		this.map.on('load', () => {
			this.loaded = true;
			this.paint();
		});
		this.map.on('click', (event) => {
			handlers.onClick(event.lngLat.lng, event.lngLat.lat, this.map.getZoom());
		});
		this.map.on('mousemove', 'hexes', (event) => {
			const feature = event.features?.[0];
			handlers.onHover(feature ? Number(feature.properties?.i) : null);
		});
		this.map.on('mouseleave', 'hexes', () => handlers.onHover(null));
		this.themeWatch.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['data-theme']
		});
	}

	/** Colours the cells: `bins[i]` is the bin of cell `i`, `palette` gives the colour of each bin. */
	setHexagons(hexagons: Hexagons, bins: number[], palette: () => readonly string[] = ramp) {
		this.palette = palette;
		const features: Feature<Polygon>[] = hexagons.outline.map((flat, i) => {
			const ring: [number, number][] = [];
			for (let k = 0; k < flat.length; k += 2) ring.push([flat[k]!, flat[k + 1]!]);
			ring.push(ring[0]!);
			return {
				type: 'Feature',
				properties: { i, bin: bins[i]!, empty: hexagons.stations[i] === 0 },
				geometry: { type: 'Polygon', coordinates: [ring] }
			};
		});
		this.whenLoaded(() => {
			(this.map.getSource('hexes') as maplibre.GeoJSONSource).setData({
				type: 'FeatureCollection',
				features
			});
			this.paint();
		});
	}

	/** The places a station reaches, and the station itself; `null` clears them. */
	setOrigin(origin: { lon: number; lat: number } | null, places: Reached[]) {
		this.picked = origin !== null;
		this.whenLoaded(() => {
			this.paint();
			const dots: Feature<Point>[] = places.map((p) => ({
				type: 'Feature',
				properties: { class: timeClass(p.minutes) },
				geometry: { type: 'Point', coordinates: [p.lon, p.lat] }
			}));
			(this.map.getSource('reached') as maplibre.GeoJSONSource).setData({
				type: 'FeatureCollection',
				features: dots
			});
			(this.map.getSource('origin') as maplibre.GeoJSONSource).setData(
				origin
					? {
							type: 'FeatureCollection',
							features: [
								{
									type: 'Feature',
									properties: {},
									geometry: { type: 'Point', coordinates: [origin.lon, origin.lat] }
								}
							]
						}
					: empty
			);
		});
	}

	/** Shows hexagons without a station in a lighter hand, and a picked origin's reach on top. */
	private paint() {
		if (!this.loaded) return;
		const style = getComputedStyle(document.documentElement);
		const value = (name: string) => style.getPropertyValue(name).trim();
		const colours = this.palette();
		const set = (layer: string, prop: string, v: unknown) =>
			this.map.setPaintProperty(layer, prop as never, v as never);
		set('paper', 'background-color', value('--paper'));
		set('hexes', 'fill-color', [
			'match',
			['get', 'bin'],
			...colours.flatMap((c, i) => [i, c]),
			colours[0]
		]);
		const back = this.picked ? 0.3 : 1;
		set('hexes', 'fill-opacity', ['case', ['get', 'empty'], 0.45 * back, back]);
		set('hex-edge', 'line-color', value('--paper'));
		set('hex-edge', 'line-width', ['interpolate', ['linear'], ['zoom'], 6, 0.2, 10, 0.8]);
		set('hex-edge', 'line-opacity', 0.6);
		set('lakes', 'fill-color', value('--lake'));
		set('lakes', 'fill-outline-color', value('--shore'));
		set('borders', 'line-color', value('--ink'));
		set('borders', 'line-width', 1);
		set('borders', 'line-dasharray', [5, 3]);
		// Near is dark and large; far is light and small: size is the second cue.
		const ink = value('--ink');
		set('reached', 'circle-color', [
			'match',
			['get', 'class'],
			0,
			ink,
			1,
			value('--ink2'),
			value('--mid')
		]);
		set('reached', 'circle-radius', [
			'match',
			['get', 'class'],
			0,
			RADII[0],
			1,
			RADII[1],
			RADII[2]
		]);
		set('reached', 'circle-stroke-color', value('--paper'));
		set('reached', 'circle-stroke-width', 0.6);
		set('origin-ring', 'circle-radius', 11);
		set('origin-ring', 'circle-color', value('--paper'));
		set('origin-ring', 'circle-stroke-color', value('--accent'));
		set('origin-ring', 'circle-stroke-width', 2.5);
		set('origin', 'circle-radius', 4);
		set('origin', 'circle-color', value('--accent'));
	}

	private whenLoaded(run: () => void) {
		if (this.loaded) run();
		else this.map.once('load', run);
	}

	destroy() {
		this.themeWatch.disconnect();
		this.map.remove();
	}
}
