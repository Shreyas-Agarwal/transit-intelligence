import { describe, expect, it } from 'vitest';

import { createTimetable, NONE, type Calls } from './cascade.ts';
import { clock, departureIndex, next } from './departures.ts';
import { createHandler } from './messages.ts';
import { lateByStation, summarise, timeline } from './summary.ts';

const ASSUMPTIONS = {
	occupancy_s: 30,
	clearance_s: 30,
	min_dwell_s: 30,
	min_layover_s: 120,
	headway_s: 60
};

/** Trips as `[platform, time, lane, station]` per stop. */
const build = (...trips: [number, number, number, number][][]) => {
	const stops = trips.flatMap((t, trip) => t.map((s) => [trip, ...s]));
	const column = (at: number) => Int32Array.from(stops, (s) => s[at]!);
	const calls: Calls = {
		trip: column(0),
		platform: column(1),
		arrival: column(2),
		departure: column(2),
		lane: column(3)
	};
	return { calls, station: column(4), nextTrip: new Int32Array(trips.length).fill(NONE) };
};

/** Two trams over stations 0, 1 and 2, the second two minutes behind. */
const trams = () =>
	build(
		[
			[0, 100, NONE, 0],
			[1, 200, 5, 1],
			[2, 300, 6, 2]
		],
		[
			[0, 220, NONE, 0],
			[1, 320, 5, 1],
			[2, 420, 6, 2]
		]
	);

describe('one cascade', () => {
	const { calls, station, nextTrip } = trams();
	const table = createTimetable(calls, nextTrip, ASSUMPTIONS);
	const found = summarise(table, station, 0, 480);

	it('lists the other trips that run late, with when and where it began', () => {
		expect(found.trips).toHaveLength(1);
		expect(found.trips[0]).toMatchObject({ trip: 1, station: 0, from: 610 });
		expect(found.totalSeconds).toBe(found.trips[0]!.worstSeconds);
		expect(found.until).toBe(found.arrivals.at(-1)!.at);
	});

	it('draws the stretches the held tram and the one behind run late over', () => {
		expect(found.stretches.filter((s) => s.from === 0 && s.to === 1)).toHaveLength(2);
	});

	it('adds up the lateness that has arrived by a time', () => {
		const all = lateByStation(found.arrivals, found.until!);
		expect([...all.keys()].sort()).toEqual([0, 1, 2]);
		expect(lateByStation(found.arrivals, 0).size).toBe(0);
	});

	it('counts the late trips in each five minutes', () => {
		const slots = timeline(found.arrivals, 100, found.until!);
		expect(slots[0]).toEqual({ at: 0, trips: 0, levels: [0, 0, 0, 0] });
		expect(Math.max(...slots.map((s) => s.trips))).toBe(1);
	});
});

describe('how far a delay is from the held vehicle', () => {
	// Three trams over the same two stretches, two minutes apart.
	const tram = (start: number): [number, number, number, number][] => [
		[0, start, NONE, 0],
		[1, start + 100, 5, 1],
		[2, start + 200, 6, 2]
	];
	const { calls, station, nextTrip } = build(tram(100), tram(220), tram(340));
	const found = summarise(createTimetable(calls, nextTrip, ASSUMPTIONS), station, 0, 480);

	it('tells a secondary delay from a tertiary one, and what caused each', () => {
		expect(found.trips.map((t) => [t.trip, t.level, t.behind])).toEqual([
			[1, 1, 0],
			[2, 2, 1]
		]);
		expect(new Set(found.stretches.map((s) => s.level))).toEqual(new Set([0, 1, 2]));
	});
});

describe('the departures to hold', () => {
	const { calls, station } = trams();
	const trips = { line: ['2', '2'], mode: ['tram', 'tram'], headsign: ['C', 'C'] };
	const index = departureIndex(calls, station, trips, [true, true, true]);

	it('are found by line, stop and time, but not where a trip ends', () => {
		const [line] = index.lines;
		expect(index.lines).toHaveLength(1);
		expect(index.stops(line!.id)).toEqual([0, 1]);
		expect(index.departures(line!.id, 0).map((d) => d.time)).toEqual([100, 220]);
		expect(next(index.departures(line!.id, 0), 101)?.call).toBe(3);
		expect(next(index.departures(line!.id, 0), 9999)?.call).toBe(3);
		expect(index.at(2)).toEqual([]);
		expect(index.lineOf(1)).toBe(line!.id);
	});

	it('leave out stations outside the region', () => {
		const outside = departureIndex(calls, station, trips, [false, true, true]);
		expect(outside.stops(outside.lines[0]!.id)).toEqual([1]);
	});

	it('are shown on a 24 hour clock', () => {
		expect([clock(7 * 3600 + 17 * 60), clock(25 * 3600)]).toEqual(['07:17', '01:00']);
	});
});

describe('the worker', () => {
	const { calls, station, nextTrip } = trams();

	it('runs a hold once the timetable is loaded', () => {
		const handle = createHandler();
		expect(handle({ id: 1, type: 'run', held: 0, delayS: 480 })).toMatchObject({
			error: 'The timetable is not loaded yet'
		});
		handle({ id: 2, type: 'load', calls, station, nextTrip, assumptions: ASSUMPTIONS });
		expect(handle({ id: 3, type: 'run', held: 0, delayS: 480 })).toMatchObject({
			id: 3,
			value: { trips: [{ trip: 1 }] }
		});
	});
});
