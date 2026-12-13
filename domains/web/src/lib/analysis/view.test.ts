import { expect, it } from 'vitest';

import { contextOf, cutNote, cutsOf, minutes, percent, ranks, type CutRow } from './view.ts';

const row = (kind: CutRow['kind'], walk_m: number, station: number): CutRow => ({
	day: 'weekdays',
	band: 'am_peak',
	walk_m,
	kind,
	station,
	other: kind === 'link' ? station + 1 : null,
	departures: 0,
	cut: []
});

it('keeps the order of the rows of one context and kind', () => {
	const rows = [row('station', 250, 2), row('link', 250, 1), row('station', 0, 9)];
	const context = { day: 'weekdays', band: 'am_peak', walk: 250 } as const;

	expect(
		cutsOf([...rows, row('station', 250, 1)], context, 'station').map((r) => r.station)
	).toEqual([2, 1]);
	expect(contextOf([], context)).toBeUndefined();
});

it('ranks the most central station first, ties by key', () => {
	const found = ranks(
		new Map([
			[3, 0.1],
			[1, 0.5],
			[2, 0.1]
		])
	);

	expect([found.get(1), found.get(2), found.get(3)]).toEqual([1, 2, 3]);
});

it('words shares, times and groups that reach outside the box', () => {
	expect(percent(0.0304)).toBe('3.0%');
	expect(minutes(84)).toBe('1.4');
	expect(cutNote([1, 2, 3], new Set([1]))).toBe('2 beyond the Zurich box: may have other routes');
	expect(cutNote([1], new Set([1]))).toBe('');
});
