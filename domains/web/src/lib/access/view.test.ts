import { describe, expect, it } from 'vitest';

import type { Network, Stations } from './data';
import {
	binEdges,
	clock,
	diffBin,
	diffEdges,
	diffLabels,
	binLabels,
	binOf,
	cantonRows,
	closureLosses,
	lorenzPath,
	nearestStation,
	nice,
	percent,
	pickRadius,
	signed,
	timeClass,
	usesText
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

describe('change between two cells', () => {
	const changes = [-120, -40, -5, 0, 3, 50, 300, -300];

	it('takes three edges from the size of the changes', () => {
		const edges = diffEdges(changes);
		expect(edges.length).toBeGreaterThan(0);
		expect(edges.length).toBeLessThanOrEqual(3);
		expect(edges).toEqual([...edges].sort((a, b) => a - b));
		expect(diffEdges([0, 0])).toEqual([]);
	});

	it('puts no change in the middle, losses below it and gains above it', () => {
		const edges = [5, 50, 200];
		expect([0, 4, -4, 5, -5, 60, -60, 250, -250].map((c) => diffBin(c, edges))).toEqual([
			3, 4, 2, 4, 2, 5, 1, 6, 0
		]);
		expect(diffBin(7, [])).toBe(3);
	});

	it('prints the sign in every label and keeps seven entries', () => {
		expect(diffLabels([5, 50, 200])).toEqual([
			'−200 or more',
			'−50–199',
			'−5–49',
			'no change',
			'+5–49',
			'+50–199',
			'+200 or more'
		]);
		const short = diffLabels([5, 50]);
		expect(short).toHaveLength(7);
		expect(short[3]).toBe('no change');
		expect(short.filter((l) => l.startsWith('−'))).toHaveLength(2);
	});

	it('writes a signed number', () => {
		expect([signed(12), signed(-1234), signed(0)]).toEqual(['+12', '−1,234', '0']);
	});
});

it('writes a clock time, with the next day marked', () => {
	expect(clock(23 * 3600 + 41 * 60)).toBe('23:41');
	expect(clock(25 * 3600 + 5 * 60)).toBe('01:05 (+1)');
	expect(clock(null)).toBeNull();
});

describe('modes', () => {
	it('names the most used modes, most used first', () => {
		expect(usesText({ ferry: 0.001, rail: 0.62, bus: 0.95, tram: 0.167 })).toBe(
			'bus 95%, rail 62%, tram 17%'
		);
		expect(usesText({ rail: 0.5, bus: 0.5 }, 1)).toBe('bus 50%');
	});
});

describe('closures at a station', () => {
	const table = { idx: [4, 9], all: [100, 50], a: [40, 50], b: [100, 50], c: [10, 50], d: [40, 0] };

	it('lists only those that take reach away, the largest loss first', () => {
		expect(closureLosses(table, 0, ['d', 'b', 'a', 'c'])).toEqual([
			{ slug: 'c', after: 10 },
			{ slug: 'a', after: 40 },
			{ slug: 'd', after: 40 }
		]);
	});

	it('is empty where nothing is lost, and leaves out a closure it does not know', () => {
		expect(closureLosses(table, 1, ['a', 'b', 'c', 'x'])).toEqual([]);
	});
});
