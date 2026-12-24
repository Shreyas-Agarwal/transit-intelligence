/**
 * The municipality map: every municipality with a station, coloured by a measure, the lowest tenth
 * of R(60) outlined in ink. Plain TypeScript like the other maps (ADR 0013); no basemap, the
 * context file draws the lakes and the border (ADR 0018).
 */
import * as maplibre from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import './map.css';

import type { FeatureCollection } from 'geojson';

import type { MunicipalityLayer } from '../access/data';
import { ramp } from '../access/view';

maplibre.setWorkerUrl(workerUrl);

const empty: FeatureCollection = { type: 'FeatureCollection', features: [] };
const SWITZERLAND: [[number, number], [number, number]] = [
	[5.9, 45.75],
	[10.6, 47.85]
];
const kind = (name: string): maplibre.FilterSpecification => ['==', ['get', 'kind'], name];

export class MunicipalityMap {
	readonly map: maplibre.Map;
	private loaded = false;
	private palette: () => readonly string[] = ramp;
	private themeWatch = new MutationObserver(() => this.paint());

	constructor(
		container: HTMLElement,
		handlers: { onHover: (bfs: number | null) => void; onClick: (bfs: number | null) => void }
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
					munis: { type: 'geojson', data: empty, promoteId: 'bfs' }
				},
				layers: [
					{ id: 'paper', type: 'background' },
					{ id: 'munis', type: 'fill', source: 'munis' },
					{ id: 'muni-edge', type: 'line', source: 'munis' },
					{ id: 'decile', type: 'line', source: 'munis', filter: ['==', ['get', 'decile'], true] },
					{ id: 'picked', type: 'line', source: 'munis', filter: ['==', ['get', 'bfs'], -1] },
					{ id: 'lakes', type: 'fill', source: 'context', filter: kind('lake') },
					{ id: 'borders', type: 'line', source: 'context', filter: kind('border') }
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
		const at = (event: maplibre.MapMouseEvent) => {
			const feature = this.map.queryRenderedFeatures(event.point, { layers: ['munis'] })[0];
			return feature ? Number(feature.properties?.bfs) : null;
		};
		this.map.on('mousemove', (event) => handlers.onHover(at(event)));
		this.map.on('mouseout', () => handlers.onHover(null));
		this.map.on('click', (event) => handlers.onClick(at(event)));
		this.themeWatch.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['data-theme']
		});
	}

	/** Draws the municipalities; `bins[bfs]` is the bin of each, `palette` the colour of each bin. */
	setMunicipalities(
		layer: MunicipalityLayer,
		bins: Readonly<Record<number, number>>,
		palette: () => readonly string[] = ramp
	) {
		this.palette = palette;
		const data = {
			...layer,
			features: layer.features.map((f) => ({
				...f,
				properties: { ...f.properties, bin: bins[f.properties.bfs] ?? 0 }
			}))
		};
		this.whenLoaded(() => {
			(this.map.getSource('munis') as maplibre.GeoJSONSource).setData(data as never);
			this.paint();
		});
	}

	/** Outlines one municipality, or none. */
	setPicked(bfs: number | null) {
		this.whenLoaded(() => {
			this.map.setFilter('picked', ['==', ['get', 'bfs'], bfs ?? -1]);
		});
	}

	private paint() {
		if (!this.loaded) return;
		const style = getComputedStyle(document.documentElement);
		const value = (name: string) => style.getPropertyValue(name).trim();
		const set = (layer: string, prop: string, v: unknown) =>
			this.map.setPaintProperty(layer, prop as never, v as never);
		const colours = this.palette();
		set('paper', 'background-color', value('--paper'));
		set('munis', 'fill-color', [
			'match',
			['get', 'bin'],
			...colours.flatMap((c, i) => [i, c]),
			colours[0]
		]);
		set('muni-edge', 'line-color', value('--paper'));
		set('muni-edge', 'line-width', ['interpolate', ['linear'], ['zoom'], 6, 0.2, 10, 0.8]);
		// The lowest tenth of R(60) is outlined, a second cue besides the colour.
		set('decile', 'line-color', value('--accent'));
		set('decile', 'line-width', ['interpolate', ['linear'], ['zoom'], 6, 1.2, 10, 2.4]);
		set('picked', 'line-color', value('--ink'));
		set('picked', 'line-width', 3);
		set('lakes', 'fill-color', value('--lake'));
		set('lakes', 'fill-outline-color', value('--shore'));
		set('borders', 'line-color', value('--ink'));
		set('borders', 'line-width', 1);
		set('borders', 'line-dasharray', [5, 3]);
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
