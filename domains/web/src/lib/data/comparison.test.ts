import { describe, expect, it } from 'vitest';

import {
	buildDiff,
	clock,
	defaultDates,
	STATUSES,
	visibleLines,
	type ComparedLine,
	type Comparison,
	type View
} from './comparison';

function line(id: string, change: Partial<ComparedLine>): ComparedLine {
	const day = { trips: 1, first_departure: 0, last_departure: 0, off_route: 0 };
	return {
		id,
		mode: 'tram',
		line: id,
		operator: null,
		status: 'unchanged',
		old: day,
		new: day,
		runs_removed: 0,
		runs_added: 0,
		stations_lost: [],
		stations_gained: [],
		segments_lost: [],
		segments_gained: [],
		segments_kept: [],
		...change
	};
}

// Stations 0-3 in a row. Line 4 moves its end from 2 to 3; line 5 still serves 1-2.
const comparison: Comparison = {
	old: { date: '2026-12-09', timetable: 't', trips: 2 },
	new: { date: '2026-12-16', timetable: 't', trips: 2 },
	stations: [0, 1, 2, 3].map((i) => ({ name: `S${i}`, lon: 8 + i / 100, lat: 47 })),
	lines: [
		line('4', {
			status: 'route_changed',
			segments_kept: [[0, 1]],
			segments_lost: [[1, 2]],
			segments_gained: [[1, 3]],
			stations_lost: [2],
			stations_gained: [3]
		}),
		line('5', { segments_kept: [[1, 2]] })
	]
};

const view: View = { mode: 'all', statuses: new Set(STATUSES), selected: null };
const states = (v: View) =>
	Object.fromEntries(buildDiff(comparison, v).segments.map((s) => [s.names.join('-'), s.state]));

describe('buildDiff', () => {
	it('draws a line in its own colour, also on track others still use', () => {
		const removed = {
			...comparison,
			lines: [
				line('9', { status: 'removed', segments_lost: [[1, 2]] }),
				line('5', { segments_kept: [[1, 2]] })
			]
		};
		const only = { ...view, statuses: new Set(['removed'] as const) };
		expect(buildDiff(removed, only).segments).toMatchObject([
			{ state: 'removed', lines: ['9'], served: true }
		]);
	});

	it('puts different statuses on one link side by side', () => {
		const shared = {
			...comparison,
			lines: [
				line('9', { status: 'removed', segments_lost: [[0, 1]] }),
				line('4', { status: 'schedule_changed', segments_kept: [[0, 1]] })
			]
		};
		expect(buildDiff(shared, view).segments.map((s) => [s.state, s.lane])).toEqual([
			['removed', -0.5],
			['retimed', 0.5]
		]);
	});

	it('shows a selected line’s own gains and losses', () => {
		expect(states({ ...view, selected: '4' })).toEqual({
			'S0-S1': 'changed',
			'S1-S2': 'removed',
			'S1-S3': 'added'
		});
		const { stops } = buildDiff(comparison, { ...view, selected: '4' });
		expect(stops.map((s) => [s.name, s.state])).toEqual([
			['S3', 'added'],
			['S2', 'removed']
		]);
	});

	it('greys what is filtered out, and drops links no longer served', () => {
		const none = { ...view, statuses: new Set<never>() };
		expect(states(none)).toEqual({ 'S0-S1': 'same', 'S1-S2': 'same', 'S1-S3': 'same' });
		expect(visibleLines(comparison, none)).toEqual([]);
	});
});

describe('map badges', () => {
	it('writes a changed line’s number on a link it gained', () => {
		expect(buildDiff(comparison, view).badges).toEqual([
			{ line: '4', state: 'changed', lon: 8.02, lat: 47 }
		]);
	});

	it('writes none for a line whose times alone changed', () => {
		const retimed = {
			...comparison,
			lines: [line('5', { status: 'schedule_changed', segments_kept: [[1, 2]] })]
		};
		expect(buildDiff(retimed, view).badges).toEqual([]);
	});
});

describe('defaultDates', () => {
	it('takes the Wednesdays either side of today', () => {
		expect(defaultDates('2026-12-13', '2026-12-17')).toEqual({
			old: '2026-12-09',
			new: '2026-12-16'
		});
		expect(defaultDates('2026-12-09', '2027-12-11')).toEqual({
			old: '2026-12-09',
			new: '2026-12-16'
		});
	});

	it('stays inside the timetable', () => {
		expect(defaultDates('2027-03-01', '2026-12-17')).toEqual({
			old: '2026-12-09',
			new: '2026-12-16'
		});
	});
});

it('writes times past midnight as the next day', () => {
	expect(clock(5 * 3600 + 60)).toBe('05:01');
	expect(clock(25 * 3600)).toBe('01:00 next day');
	expect(clock(null)).toBe('–');
});
