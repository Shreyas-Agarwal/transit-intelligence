/**
 * Vehicles on a canvas over the map. Moving a couple of thousand points every
 * frame is cheap here; a map source would be rebuilt each time.
 */
import type * as maplibre from 'maplibre-gl';

import { modeSlot, MODES } from './weights';

export interface Marker {
	lon: number;
	lat: number;
	mode: string;
	/** Written beside the vehicle when there is room to read it. */
	label: string;
	/** Ringed, as the one the card describes. */
	followed?: boolean;
}

type Slot = (typeof MODES)[number] | 'other';

const RADIUS = 4;
/** From this zoom, line numbers are shown. */
const LABEL_ZOOM = 13;

/** A shape per mode, so that colour is never the only difference. */
function trace(path: Path2D, slot: Slot, x: number, y: number, r: number): void {
	const polygon = (points: [number, number][]) => {
		points.forEach(([dx, dy], i) => path[i ? 'lineTo' : 'moveTo'](x + dx * r, y + dy * r));
		path.closePath();
	};
	if (slot === 'rail') path.rect(x - r, y - r, 2 * r, 2 * r);
	else if (slot === 'bus')
		polygon([
			[0, -1.3],
			[1.3, 0],
			[0, 1.3],
			[-1.3, 0]
		]);
	else if (slot === 'ferry')
		polygon([
			[0, -1.3],
			[1.2, 0.9],
			[-1.2, 0.9]
		]);
	else if (slot === 'funicular')
		polygon([
			[-1.3, -0.6],
			[1.3, -0.6],
			[1.3, 0.6],
			[-1.3, 0.6]
		]);
	else {
		path.moveTo(x + r, y);
		path.arc(x, y, r, 0, Math.PI * 2);
	}
}

export class VehicleLayer {
	private canvas = document.createElement('canvas');
	private markers: Marker[] = [];
	private screen: { x: number; y: number }[] = [];
	private alwaysLabel = false;
	private redraw = () => this.draw();
	// A paused clock would otherwise keep the old theme's colours.
	private themeWatch = new MutationObserver(this.redraw);

	constructor(private map: maplibre.Map) {
		this.canvas.style.cssText = 'position:absolute;inset:0;pointer-events:none';
		map.getCanvas().after(this.canvas);
		map.on('move', this.redraw);
		map.on('resize', this.redraw);
		this.themeWatch.observe(document.documentElement, { attributeFilter: ['data-theme'] });
	}

	set(markers: Marker[], alwaysLabel = false): void {
		this.markers = markers;
		this.alwaysLabel = alwaysLabel;
		this.draw();
	}

	/** The index of the marker under the pointer, if any. */
	at(x: number, y: number): number | null {
		let best: number | null = null;
		let distance = (RADIUS + 4) ** 2;
		this.screen.forEach((point, i) => {
			const d = (point.x - x) ** 2 + (point.y - y) ** 2;
			if (d <= distance) [best, distance] = [i, d];
		});
		return best;
	}

	destroy(): void {
		this.map.off('move', this.redraw);
		this.map.off('resize', this.redraw);
		this.themeWatch.disconnect();
		this.canvas.remove();
	}

	private draw(): void {
		const { clientWidth: width, clientHeight: height } = this.map.getContainer();
		const ratio = window.devicePixelRatio || 1;
		if (this.canvas.width !== width * ratio || this.canvas.height !== height * ratio) {
			this.canvas.width = width * ratio;
			this.canvas.height = height * ratio;
			this.canvas.style.width = `${width}px`;
			this.canvas.style.height = `${height}px`;
		}
		const context = this.canvas.getContext('2d');
		if (!context) return;
		context.setTransform(ratio, 0, 0, ratio, 0, 0);
		context.clearRect(0, 0, width, height);

		const style = getComputedStyle(document.documentElement);
		const value = (name: string) => style.getPropertyValue(name).trim();
		const radius = this.map.getZoom() >= LABEL_ZOOM ? RADIUS + 1.5 : RADIUS;
		const paths = new Map<Slot, Path2D>();
		this.screen = this.markers.map((marker) => this.map.project([marker.lon, marker.lat]));
		this.screen.forEach(({ x, y }, i) => {
			if (x < -10 || y < -10 || x > width + 10 || y > height + 10) return;
			const slot = modeSlot(this.markers[i]!.mode);
			let path = paths.get(slot);
			if (!path) paths.set(slot, (path = new Path2D()));
			trace(path, slot, x, y, radius);
		});
		context.lineWidth = 1.5;
		context.strokeStyle = value('--paper');
		// All ink: the shape says the mode.
		context.fillStyle = value('--ink');
		for (const path of paths.values()) {
			context.stroke(path);
			context.fill(path);
		}

		const ringed = this.markers.findIndex((marker) => marker.followed);
		if (ringed >= 0) {
			const { x, y } = this.screen[ringed]!;
			context.strokeStyle = value('--ink');
			context.lineWidth = 1.6;
			context.beginPath();
			context.arc(x, y, radius + 7, 0, Math.PI * 2);
			context.stroke();
			context.strokeStyle = value('--paper');
		}

		if (!this.alwaysLabel && this.map.getZoom() < LABEL_ZOOM) return;
		context.font = "600 11px 'Inter Tight', system-ui, sans-serif";
		context.fillStyle = value('--ink');
		context.lineWidth = 3;
		this.screen.forEach(({ x, y }, i) => {
			if (x < 0 || y < 0 || x > width || y > height) return;
			const { label } = this.markers[i]!;
			context.strokeText(label, x + radius + 3, y + 4);
			context.fillText(label, x + radius + 3, y + 4);
		});
	}
}
