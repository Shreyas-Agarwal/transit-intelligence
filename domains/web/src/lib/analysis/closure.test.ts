import { describe, expect, it } from 'vitest';

import fixture from '../../../../ingestion/transform/tests/fixtures/cuts.json';
import { createSimulator } from './closure.ts';
import type { Pair, Ride, Scenario, Station } from './graph.ts';

/** About 150 m apart, west to east. */
const station = (key: number, extra: Partial<Station> = {}): Station => ({
	key,
	lat: 47,
	lon: 8 + key * 0.002,
	inside: true,
	...extra
});
const bothWays = (pairs: number[][], seconds = 120): Ride[] =>
	pairs.flatMap(([source, target]) => [
		{ source: source!, target: target!, seconds },
		{ source: target!, target: source!, seconds }
	]);
const stationsOf = (rides: Ride[]) =>
	[...new Set(rides.flatMap((r) => [r.source, r.target]))].map((key) => station(key));
const closing = (stations: number[] = [], links: Pair[] = []): Scenario => ({
	stations,
	links,
	shuttles: []
});
const simulate = (rides: Ride[], walks: Ride[] = []) =>
	createSimulator(stationsOf(rides), rides, walks);

describe('cut-off stations agree with the Python analysis', () => {
	const rides = bothWays(fixture.rides);
	const walks = fixture.walks.map(([source, target]) => ({
		source: source!,
		target: target!,
		seconds: 60
	}));
	const stations = [...new Set(fixture.rides.flat())].map((key) => station(key));
	const simulator = createSimulator(stations, rides, walks);
	const expected = new Map(fixture.station_cuts.map((c) => [c.station, c.cut]));

	it('serves the same stations', () => {
		expect(simulator.stations).toBe(fixture.stations);
	});
	it.each(stations.slice(0, fixture.stations).map((s) => s.key))('closing station %i', (key) => {
		expect(simulator.cutOff(closing([key]))).toEqual(expected.get(key) ?? []);
	});
	it.each(fixture.link_cuts)('closing link $station-$link', ({ station: a, link: b, cut }) => {
		expect(simulator.cutOff(closing([], [[a, b]]))).toEqual(cut);
	});
});

describe('journeys', () => {
	// A square: 1-2-3 is two minutes a hop, the way round through 4 five minutes a hop.
	const square = [
		...bothWays([
			[1, 2],
			[2, 3]
		]),
		...bothWays(
			[
				[3, 4],
				[4, 1]
			],
			300
		)
	];

	it('changes nothing when nothing closes', () => {
		expect(simulate(square).impact()).toEqual({
			unreachable: 0,
			slower: 0,
			meanAddedSeconds: 0,
			cutOff: [],
			places: []
		});
	});

	it('takes the longer way round a closed station', () => {
		const impact = simulate(square).impact(closing([2]));

		expect(impact.unreachable).toBe(0);
		// Of the six journeys between 1, 3 and 4, only the two between 1 and 3 slow down.
		expect(impact.slower).toBeCloseTo(2 / 6);
		expect(impact.meanAddedSeconds).toBe(600 - 240);
		expect(impact.places.map((p) => [p.key, p.addedSeconds])).toEqual([
			[1, 180],
			[3, 180]
		]);
	});

	it('follows one-way running', () => {
		const loop = [
			[1, 2],
			[2, 3],
			[3, 1]
		].map(([source, target]) => ({ source: source!, target: target!, seconds: 60 }));

		// Without the arc 1 to 2 the other direction does not exist either.
		expect(simulate(loop).impact(closing([], [[1, 2]])).unreachable).toBeGreaterThan(0);
		expect(simulate(loop).impact().unreachable).toBe(0);
	});

	it('keeps the walk when a link closes', () => {
		const chain = bothWays([
			[1, 2],
			[2, 3]
		]);
		const impact = simulate(chain, [{ source: 1, target: 2, seconds: 500 }]).impact(
			closing([], [[1, 2]])
		);

		expect(impact.unreachable).toBe(0);
		expect(impact.cutOff).toEqual([]);
		expect(impact.slower).toBeCloseTo(4 / 6);
	});

	it('counts only journeys between stations inside the region', () => {
		const chain = bothWays([
			[1, 2],
			[2, 3]
		]);
		const stations = [station(1), station(2), station(3, { inside: false })];

		const impact = createSimulator(stations, chain, []).impact(closing([2]));

		expect(impact.unreachable).toBe(0);
		expect(impact.cutOff).toEqual([3]);
	});
});

describe('recovery', () => {
	// A chain 1-6; closing 3 leaves 1-2 cut off from 4-5-6.
	const chain = bothWays([
		[1, 2],
		[2, 3],
		[3, 4],
		[4, 5],
		[5, 6]
	]);

	it('suggests the shortest shuttle that joins the two sides again', () => {
		const [best] = simulate(chain).suggestShuttles(closing([3]));

		expect([best!.shuttle.a, best!.shuttle.b]).toEqual([2, 4]);
		expect(best!.reconnected).toBe(2);
		expect(best!.after.unreachable).toBe(0);
		expect(best!.shuttle.seconds).toBeCloseTo((best!.shuttle.metres * 1.3) / 5 + 300);
	});

	it('prefers, of two that join the same stations, the one with the faster journeys', () => {
		// Closing 3 again, with a slow ride 2-1 so that joining at 1 is worse than at 2.
		const slow = [...bothWays([[1, 2]], 900), ...chain.filter((r) => r.source + r.target !== 3)];
		const [best] = simulate(slow).suggestShuttles(closing([3]));

		expect([best!.shuttle.a, best!.shuttle.b]).toEqual([2, 4]);
	});

	it('suggests nothing when nothing is closed', () => {
		expect(simulate(chain).suggestShuttles(closing())).toEqual([]);
	});

	it('takes a shuttle that was already added into account', () => {
		const simulator = simulate(chain);
		const [best] = simulator.suggestShuttles(closing([3]));
		const after = { ...closing([3]), shuttles: [best!.shuttle] };

		expect(simulator.impact(after).unreachable).toBe(0);
		expect(simulator.suggestShuttles(after).every((s) => s.reconnected === 0)).toBe(true);
	});

	it('reopens first what brings back the most journeys', () => {
		const order = simulate(chain).reopeningOrder(closing([2, 4]));

		// With 4 open again, 3-6 are one piece; with 2 open, only 1-3 are.
		expect(order.map((o) => o.station)).toEqual([4, 2]);
		expect(order[0]!.after.unreachable).toBeLessThan(order[1]!.after.unreachable);
	});
});
