/** Turns trips on directed edges into the lines and dots the map draws. */
import type { Edge, Station } from '../data/network';

/** Lower bound of each line class above the first, in trips per hour. */
export const CLASS_BREAKS = [3, 6, 12];

export function weightClass(tripsPerHour: number): number {
	return CLASS_BREAKS.filter((bound) => tripsPerHour >= bound).length;
}

export interface Line {
	coordinates: [number, number][];
	mode: string;
	source: number;
	target: number;
	/** Trips per hour, source to target and back. */
	forward: number;
	backward: number;
	weightClass: number;
}

/**
 * One line per station pair and mode. The two directions of a link lie on top
 * of each other, so they share a line, weighted by the busier one.
 */
export function buildLines(edges: Edge[], trips: Map<number, number>, hours: number): Line[] {
	const lines = new Map<string, Line>();
	for (const edge of edges) {
		const perHour = (trips.get(edge.key) ?? 0) / hours;
		if (perHour <= 0) continue;
		const reversed = edge.source > edge.target;
		const [a, b] = reversed ? [edge.target, edge.source] : [edge.source, edge.target];
		const id = `${a}:${b}:${edge.mode}`;
		let line = lines.get(id);
		if (!line) {
			line = {
				coordinates: reversed ? [...edge.coordinates].reverse() : edge.coordinates,
				mode: edge.mode,
				source: a,
				target: b,
				forward: 0,
				backward: 0,
				weightClass: 0
			};
			lines.set(id, line);
		}
		if (reversed) line.backward += perHour;
		else line.forward += perHour;
		line.weightClass = weightClass(Math.max(line.forward, line.backward));
	}
	// Busiest last, so it is drawn on top.
	return [...lines.values()].sort((x, y) => x.weightClass - y.weightClass);
}

/** Above this ratio between its directions' trips a link is drawn with an arrow. */
export const DIRECTION_RATIO = 1.25;

/**
 * Which way a line is busier: 1 along its coordinates (source to target), -1 against them, 0 where
 * the directions are about equal. A link that runs one way only has no trips the other way.
 */
export function direction(line: Pick<Line, 'forward' | 'backward'>): -1 | 0 | 1 {
	const { forward, backward } = line;
	if (forward > backward * DIRECTION_RATIO) return 1;
	if (backward > forward * DIRECTION_RATIO) return -1;
	return 0;
}

/** Fixed order, so a mode keeps its colour and its side of a shared link. */
export const MODES = ['rail', 'tram', 'bus', 'ferry', 'funicular'] as const;

/** The colour slot a mode is drawn in; anything unlisted shares `other`. */
export function modeSlot(mode: string): (typeof MODES)[number] | 'other' {
	return MODES.find((m) => m === mode) ?? 'other';
}

/**
 * Sideways offset in pixels for each line, so that the modes sharing a station
 * pair run side by side. `widths` are the drawn widths of `lines`. A lane's
 * side is fixed by compass direction, not by which station comes first, so it
 * does not swap from one link of a corridor to the next.
 */
export function laneOffsets(lines: Line[], widths: number[], gap: number): number[] {
	const pairs = new Map<string, number[]>();
	lines.forEach((line, i) => {
		const id = `${line.source}:${line.target}`;
		pairs.set(id, [...(pairs.get(id) ?? []), i]);
	});
	const offsets = lines.map(() => 0);
	const rank = (i: number) => {
		const slot = modeSlot(lines[i]!.mode);
		return slot === 'other' ? MODES.length : MODES.indexOf(slot);
	};
	for (const members of pairs.values()) {
		if (members.length < 2) continue;
		members.sort((a, b) => rank(a) - rank(b));
		const total = members.reduce((sum, i) => sum + widths[i]!, gap * (members.length - 1));
		let edge = -total / 2;
		for (const i of members) {
			const centre = edge + widths[i]! / 2;
			edge += widths[i]! + gap;
			// MapLibre offsets to the right of the line's own direction.
			const [x1, y1] = lines[i]!.coordinates[0]!;
			const [x2, y2] = lines[i]!.coordinates.at(-1)!;
			offsets[i] = x2 - x1 + 0.35 * (y2 - y1) >= 0 ? centre : -centre;
		}
	}
	return offsets;
}

export interface Dot extends Station {
	/** Departures per hour from this station. */
	departures: number;
}

/** The stations that have service under the filters, busiest first. */
export function buildDots(stations: Station[], lines: Line[]): Dot[] {
	const departures = new Map<number, number>();
	for (const line of lines) {
		departures.set(line.source, (departures.get(line.source) ?? 0) + line.forward);
		departures.set(line.target, (departures.get(line.target) ?? 0) + line.backward);
	}
	return stations
		.filter((s) => departures.has(s.key))
		.map((s) => ({ ...s, departures: departures.get(s.key) ?? 0 }))
		.sort((x, y) => y.departures - x.departures);
}
