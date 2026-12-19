import { describe, expect, it } from 'vitest';

import type { Network, Stations } from './data';
import {
	binEdges,
	binLabels,
	binOf,
	cantonRows,
	lorenzPath,
	nearestStation,
	nice,
	percent,
	pickRadius,
	timeClass
} from './view';

describe('bins', () => {
	it('rounds an edge to two figures', () => {
		expect([nice(3.4), nice(0.2), nice(137), nice(1234), nice(98765)]).toEqual([
			3, 1, 140, 1200, 99000
		]);
	});

	it('takes the edges from the positive values and never repeats one', () => {
		const values = [0, 0, 0, ...Array.from({ length: 100 }, (_, i) => i + 1)];
		const edges = binEdges(values);
		expect(edges.length).toBeLessThanOrEqual(6);
		expect(edges).toEqual([...edges].sort((a, b) => a - b));
		expect(new Set(edges).size).toBe(edges.length);
		expect(binEdges([5, 5, 5, 5])).toEqual([5]);
		expect(binEdges([0, 0])).toEqual([]);
	});

	it('puts zero alone in the first bin and the top value in the last', () => {
		const edges = [1, 10, 100];
		expect([0, 1, 9, 10, 99, 100, 5000].map((v) => binOf(v, edges))).toEqual([0, 1, 1, 2, 2, 3, 3]);
	});

	it('names each bin so that the legend can print it', () => {
		expect(binLabels([1, 10, 100])).toEqual(['none', '1–9', '10–99', '100 or more']);
		expect(binLabels([1, 2, 3])).toEqual(['none', '1', '2', '3 or more']);
		expect(binLabels([1200])).toEqual(['none', '1,200 or more']);
		expect(binLabels([])).toEqual(['none']);
	});
});

it('sorts a travel time into the 30, 60 or 90 minute class', () => {
	expect([5, 30, 30.5, 60, 61, 90].map(timeClass)).toEqual([0, 0, 1, 1, 2, 2]);
});

it('draws a Lorenz curve from the bottom left, with y upwards', () => {
	expect(
		lorenzPath(
			[
				[0, 0],
				[0.5, 0.25],
				[1, 1]
			],
			100,
			50
		)
	).toBe('M0.0 50.0L50.0 37.5L100.0 0.0');
});

it('prints a small share with a decimal and a large one without', () => {
	expect([percent(0.0176), percent(0.043), percent(0.25)]).toEqual(['1.8%', '4.3%', '25%']);
});

const stations: Stations = {
	count: 4,
	idx: [10, 11, 12, 13],
	name: ['A', 'B', 'C', 'D'],
	lat: [47.0, 47.0, 46.0, 46.0],
	lon: [8.0, 8.01, 7.0, 7.0],
	canton: ['ZH', 'ZH', 'BE', 'BE'],
	r30: [0, 0, 0, 0],
	r60: [0, 10, 40, 20],
	r90: [0, 0, 0, 0],
	a30: [0, 0, 0, 0],
	a60: [0, 0, 0, 0],
	a90: [0, 0, 0, 0]
};

describe('picking', () => {
	it('finds the nearest station within the radius, else none', () => {
		expect(nearestStation(stations, 8.0004, 47.0, 200)).toBe(0);
		expect(nearestStation(stations, 8.008, 47.0, 200)).toBe(1);
		expect(nearestStation(stations, 8.5, 47.0, 200)).toBeNull();
	});

	it('allows a wider miss when zoomed out', () => {
		expect(pickRadius(6, 47)).toBeGreaterThan(pickRadius(10, 47) * 10);
	});
});

it('lists the cantons from the lowest median R(60), with the share of stations with none', () => {
	const share = { origins: 2, possible_pairs: 10, share_30: 0, share_60: 0.1, share_90: 0.2 };
	const network: Network = {
		definition: '',
		destination_places: 3,
		national: share,
		cantons: { ZH: share, BE: share }
	};
	const rows = cantonRows(stations, network);
	expect(rows.map((r) => [r.canton, r.median, r.none])).toEqual([
		['ZH', 5, 0.5],
		['BE', 30, 0]
	]);
});
