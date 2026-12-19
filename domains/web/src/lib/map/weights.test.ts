import { describe, expect, it } from 'vitest';

import type { Edge, Station } from '../data/network';
import {
	buildDots,
	buildLines,
	direction,
	laneOffsets,
	modeSlot,
	weightClass,
	type Line
} from './weights';

const edge = (key: number, source: number, target: number, mode = 'tram'): Edge => ({
	key,
	mode,
	source,
	target,
	coordinates: [
		[8 + source / 100, 47],
		[8 + target / 100, 47]
	]
});

const line = (mode: string, coordinates: [number, number][]): Line => ({
	coordinates,
	mode,
	source: 1,
	target: 2,
	forward: 1,
	backward: 1,
	weightClass: 0
});

describe('buildLines', () => {
	it('draws both directions of a link as one line weighted by the busier', () => {
		const lines = buildLines(
			[edge(1, 1, 2), edge(2, 2, 1)],
			new Map([
				[1, 6],
				[2, 36]
			]),
			3
		);

		expect(lines).toHaveLength(1);
		expect(lines[0]).toMatchObject({ forward: 2, backward: 12, weightClass: 3 });
		expect(lines[0]?.coordinates[0]).toEqual([8.01, 47]);
	});

	it('keeps modes apart and leaves out links with no trips', () => {
		const lines = buildLines(
			[edge(1, 1, 2, 'tram'), edge(2, 1, 2, 'bus'), edge(3, 2, 3)],
			new Map([
				[1, 3],
				[2, 3]
			]),
			1
		);

		expect(lines.map((l) => l.mode).sort()).toEqual(['bus', 'tram']);
	});
});

it('counts a station departure in the direction it leaves', () => {
	const stations: Station[] = [1, 2, 3].map((key) => ({ key, name: `S${key}`, lon: 8, lat: 47 }));
	const lines = buildLines([edge(1, 2, 1)], new Map([[1, 5]]), 1);

	expect(buildDots(stations, lines).map((d) => [d.key, d.departures])).toEqual([
		[2, 5],
		[1, 0]
	]);
});

it.each([
	[2.9, 0],
	[3, 1],
	[6, 2],
	[12, 3]
])('puts %s trips an hour in class %s', (trips, expected) => {
	expect(weightClass(trips)).toBe(expected);
});

describe('laneOffsets', () => {
	const east: [number, number][] = [
		[8, 47],
		[9, 47]
	];

	it('leaves a link with one mode where it is', () => {
		expect(laneOffsets([line('tram', east)], [2], 1)).toEqual([0]);
	});

	it('puts modes side by side, centred on the link, in a fixed order', () => {
		// Given busiest last, as the map draws them; rail still takes the first lane.
		expect(laneOffsets([line('bus', east), line('rail', east)], [2, 4], 1)).toEqual([2.5, -1.5]);
	});

	it('keeps a mode on the same side of the ground when the line is drawn westward', () => {
		const west = [...east].reverse() as [number, number][];
		const eastward = laneOffsets([line('tram', east), line('bus', east)], [2, 2], 1);
		const westward = laneOffsets([line('tram', west), line('bus', west)], [2, 2], 1);

		expect(westward).toEqual(eastward.map((offset) => -offset));
	});
});

it('draws an unlisted mode as other', () => {
	expect([modeSlot('tram'), modeSlot('metro')]).toEqual(['tram', 'other']);
});

describe('direction', () => {
	it.each([
		[5, 0, 1],
		[0, 5, -1],
		[10, 7, 1],
		[7, 10, -1],
		[10, 9, 0],
		[6, 6, 0],
		[0, 0, 0]
	])('%s trips one way and %s the other point %s', (forward, backward, expected) => {
		expect(direction({ forward, backward })).toBe(expected);
	});
});
