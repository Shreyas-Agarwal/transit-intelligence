import { describe, expect, it } from 'vitest';

import { ranked, shown, type PlaceRow } from './profiles.ts';
import { fit, path } from './project.ts';

const rows: PlaceRow[] = [
	[0, 20, 3.25, 0.02, 40],
	[1, 90, 9.5, 0.01, 10],
	[2, 12, 1, 0.05, 90]
];

describe('the places of an hour', () => {
	it('rank differently by each measure', () => {
		expect(ranked(rows, 'source').map((r) => r.station)).toEqual([1, 0, 2]);
		expect(ranked(rows, 'sink').map((r) => r.station)).toEqual([2, 0, 1]);
		expect(ranked(rows, 'perDeparture')[0]).toEqual({ station: 2, departures: 12, value: 90 });
	});

	it('read as minutes, a share or minutes per departure', () => {
		expect([shown(3.25, 'source'), shown(0.0312, 'sink'), shown(205.9, 'perDeparture')]).toEqual([
			'3.3',
			'3.1%',
			'206'
		]);
	});
});

describe('the small maps', () => {
	const view = fit(
		[
			[8.5, 47.36],
			[8.6, 47.4]
		],
		480,
		640,
		40
	);

	it('fit the points inside the frame with north up', () => {
		const [west, south] = view(8.5, 47.36);
		const [east, north] = view(8.6, 47.4);
		expect(west).toBeCloseTo(40);
		expect(east).toBeCloseTo(440);
		expect(north).toBeLessThan(south);
		expect((north + south) / 2).toBeCloseTo(320);
	});

	it('leave out lines that would not show', () => {
		expect(
			path(view, [
				[8.55, 47.38],
				[8.56, 47.38]
			])
		).toMatch(/^M[\d.]+ [\d.]+L/);
		expect(
			path(view, [
				[7, 46],
				[7.1, 46]
			])
		).toBe('');
	});
});
