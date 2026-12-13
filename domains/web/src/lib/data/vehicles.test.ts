import { describe, expect, it } from 'vitest';

import {
	advance,
	nextTime,
	DAY_SECONDS,
	positionOf,
	regularStops,
	selectTrips,
	timeOfDay,
	tracks,
	vehiclesAt,
	type Day,
	type VehicleTrip
} from './vehicles';

const trip = (change: Partial<VehicleTrip> = {}): VehicleTrip => ({
	line: 0,
	headsign: '',
	stops: [0, 1, 2],
	arrivals: [100, 200, 400],
	departures: [100, 260, 400],
	...change
});

const day: Day = {
	date: '2026-12-09',
	timetable: 't',
	stations: [
		{ name: 'A', lon: 8, lat: 47 },
		{ name: 'B', lon: 9, lat: 47 },
		{ name: 'C', lon: 9, lat: 48 }
	],
	lines: [
		{ mode: 'tram', line: '4', operator: null },
		{ mode: 'bus', line: '31', operator: null }
	],
	trips: [trip(), trip({ line: 1, stops: [2, 1, 0] })]
};

const at = (time: number) => positionOf(day, 0, time);

describe('positionOf', () => {
	it('is at each station at its scheduled times', () => {
		expect(at(100)).toMatchObject({ lon: 8, lat: 47, standing: true });
		expect(at(200)).toMatchObject({ lon: 9, lat: 47, standing: true });
		expect(at(400)).toMatchObject({ lon: 9, lat: 48, standing: true });
	});

	it('waits at a station until it departs', () => {
		expect(at(230)).toMatchObject({ lon: 9, lat: 47, next: 1, standing: true });
	});

	it('moves steadily between stations', () => {
		expect(at(150)).toMatchObject({ lon: 8.5, lat: 47, next: 1, standing: false });
		expect(at(330)).toMatchObject({ lon: 9, lat: 47.5, next: 2 });
	});

	it('is nowhere before it starts or after it ends', () => {
		expect(at(99)).toBeNull();
		expect(at(401)).toBeNull();
	});
});

it('selects by mode and by line', () => {
	expect(selectTrips(day, { mode: 'all', line: null })).toEqual([0, 1]);
	expect(selectTrips(day, { mode: 'bus', line: null })).toEqual([1]);
	expect(selectTrips(day, { mode: 'all', line: 0 })).toEqual([0]);
	expect(vehiclesAt(day, [1], 150).map((v) => v.line)).toEqual([1]);
});

it('draws a link once for both directions', () => {
	expect(tracks(day, [0, 1])).toHaveLength(2);
});

it('leaves what only a rare trip does out of a line’s route', () => {
	const usual = Array.from({ length: 19 }, () => trip());
	const depot = trip({ stops: [0, 2], arrivals: [0, 60], departures: [0, 60] });
	const line = { ...day, trips: [...usual, depot] };
	const all = selectTrips(line, { mode: 'all', line: 0 });
	expect(tracks(line, all)).toHaveLength(3);
	expect(tracks(line, all, 0.1)).toHaveLength(2);
	expect(regularStops(line, all).map((s) => s.name)).toEqual(['A', 'C', 'B']);
});

it('runs the clock at the chosen speed and stops at midnight', () => {
	expect(advance(0, 1000, 60)).toBe(60);
	expect(advance(DAY_SECONDS - 1, 1000, 60)).toBe(DAY_SECONDS);
	expect(timeOfDay(8 * 3600 + 5 * 60 + 9.7)).toBe('08:05:09');
});

it('gives the next departure when standing, else the next arrival', () => {
	const trip = { line: 0, headsign: '', stops: [0, 1], arrivals: [0, 100], departures: [10, 110] };
	expect(nextTime(trip, 5, true)).toBe(10);
	expect(nextTime(trip, 50, false)).toBe(100);
});
