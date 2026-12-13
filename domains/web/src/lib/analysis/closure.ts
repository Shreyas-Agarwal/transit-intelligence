/**
 * What closing stations or links does to journeys, which temporary shuttle
 * helps most, and what to reopen first.
 *
 * Journey time is riding and walking only: waiting and changing are not
 * counted, so the damage is understated. Every station inside the region weighs
 * the same, because there is no passenger demand in the data.
 */
import {
	buildGraph,
	buildNetwork,
	components,
	largest,
	NOTHING_CLOSED,
	shortestTimes,
	type Pair,
	type Ride,
	type Scenario,
	type Shuttle,
	type Station,
	type Walk
} from './graph.ts';

/** A journey is slower when it gains more than this. */
export const SLOWER_S = 60;
export const SHUTTLE = { maxMetres: 1500, detour: 1.3, metresPerSecond: 5, waitSeconds: 300 };
/** Origins a shuttle or a reopening is scored on, to keep the ranking quick. */
export const SAMPLE_ORIGINS = 200;
/** Shuttles scored on journey times, after ranking all by what they reconnect. */
const MAX_SCORED = 30;

export interface Summary {
	/** Shares of the journeys between inside stations that worked before. */
	unreachable: number;
	slower: number;
	/** Mean extra time of the slower ones. */
	meanAddedSeconds: number;
}

export interface Place {
	key: number;
	/** Mean extra time over the journeys into it that still work. */
	addedSeconds: number;
	/** Share of journeys into it that no longer work. */
	lost: number;
}

export interface Impact extends Summary {
	/** Stations no longer joined to the largest part. */
	cutOff: number[];
	/** Places still joined that lose time or journeys, most added time first. */
	places: Place[];
}

export interface Suggestion {
	shuttle: Shuttle;
	/** Cut-off stations it joins back. */
	reconnected: number;
	after: Summary;
}

export interface Reopening {
	station?: number;
	link?: Pair;
	/** With this one open again and the rest still closed. */
	after: Summary;
}

function metres(a: Station, b: Station): number {
	const radians = Math.PI / 180;
	const x = (b.lon - a.lon) * radians * Math.cos(((a.lat + b.lat) / 2) * radians);
	return 6_371_008.8 * Math.hypot(x, (b.lat - a.lat) * radians);
}

export function createSimulator(stations: Station[], rides: Ride[], walks: Walk[]) {
	const network = buildNetwork(stations, rides, walks);
	const size = network.stations.length;
	const open = buildGraph(network);
	const inside = network.stations.flatMap((s, i) => (s.inside ? [i] : []));
	const step = Math.max(1, inside.length / SAMPLE_ORIGINS);
	const sample = Array.from(
		{ length: Math.min(inside.length, SAMPLE_ORIGINS) },
		(_, i) => inside[Math.floor(i * step)]!
	);

	const baselines = new Map<number, Float64Array>();
	const baseline = (origin: number) => {
		let times = baselines.get(origin);
		if (!times) baselines.set(origin, (times = shortestTimes(open, origin)));
		return times;
	};

	/** Journeys from `origins` to the inside stations, against the open network. */
	function assess(scenario: Scenario, origins: number[]) {
		const graph = buildGraph(network, scenario);
		const worked = new Float64Array(size);
		const lost = new Float64Array(size);
		const added = new Float64Array(size);
		let pairs = 0;
		let unreachable = 0;
		let slower = 0;
		let slowerSeconds = 0;
		for (const origin of origins) {
			if (graph.closed[origin]) continue;
			const before = baseline(origin);
			const now = shortestTimes(graph, origin);
			for (const to of inside) {
				if (to === origin || graph.closed[to] || before[to] === Infinity) continue;
				pairs++;
				worked[to]!++;
				if (now[to] === Infinity) {
					unreachable++;
					lost[to]!++;
					continue;
				}
				const delta = now[to]! - before[to]!;
				added[to]! += Math.max(0, delta);
				if (delta > SLOWER_S) {
					slower++;
					slowerSeconds += delta;
				}
			}
		}
		const summary: Summary = {
			unreachable: pairs ? unreachable / pairs : 0,
			slower: pairs ? slower / pairs : 0,
			meanAddedSeconds: slower ? slowerSeconds / slower : 0
		};
		// For ranking: fewest journeys lost, then least time added.
		const totalAdded = added.reduce((sum, value) => sum + value, 0);
		return { summary, worked, lost, added, unreachable, totalAdded };
	}

	/** Stations outside the largest part that remains. */
	function cutOff(scenario: Scenario): number[] {
		const graph = buildGraph(network, scenario);
		const { label, sizes } = components(graph);
		const main = largest(sizes);
		return network.stations.flatMap((s, i) => (label[i]! >= 0 && label[i] !== main ? [s.key] : []));
	}

	function impact(scenario: Scenario): Impact {
		const found = assess(scenario, inside);
		const stranded = cutOff(scenario);
		const gone = new Set(stranded);
		const places = inside.flatMap((i): Place[] => {
			const total = found.worked[i]!;
			const still = total - found.lost[i]!;
			const place = {
				key: network.stations[i]!.key,
				addedSeconds: still ? found.added[i]! / still : 0,
				lost: total ? found.lost[i]! / total : 0
			};
			return !gone.has(place.key) && (place.addedSeconds > 0 || place.lost > 0) ? [place] : [];
		});
		places.sort((a, b) => b.addedSeconds - a.addedSeconds || b.lost - a.lost);
		return { ...found.summary, cutOff: stranded, places };
	}

	/** Pairs of open stations around the damage that a shuttle could join. */
	function candidates(scenario: Scenario): { shuttle: Shuttle; reconnected: number }[] {
		const graph = buildGraph(network, scenario);
		const { label, sizes } = components(graph);
		const main = largest(sizes);

		// Around the damage: what is cut off, and the neighbours of what closed.
		const near = new Set<number>();
		label.forEach((part, i) => {
			if (part >= 0 && part !== main) near.add(i);
		});
		const touched = [...scenario.stations, ...scenario.links.flat()];
		for (const key of touched) {
			const at = network.index.get(key);
			if (at === undefined) continue;
			if (!graph.closed[at]) near.add(at);
			const { start, to } = open.either;
			for (let arc = start[at]!; arc < start[at + 1]!; arc++) {
				if (!graph.closed[to[arc]!]) near.add(to[arc]!);
			}
		}

		const joined = (a: number, b: number) => {
			const { start, to } = graph.either;
			for (let arc = start[a]!; arc < start[a + 1]!; arc++) if (to[arc] === b) return true;
			return false;
		};
		const list = [...near].sort((a, b) => a - b);
		const found: { shuttle: Shuttle; reconnected: number }[] = [];
		for (const [n, a] of list.entries()) {
			for (const b of list.slice(n + 1)) {
				const distance = metres(network.stations[a]!, network.stations[b]!);
				if (distance > SHUTTLE.maxMetres || joined(a, b)) continue;
				const [partA, partB] = [label[a]!, label[b]!];
				const reconnected =
					partA === partB ? 0 : partA === main ? sizes[partB]! : partB === main ? sizes[partA]! : 0;
				const seconds = (distance * SHUTTLE.detour) / SHUTTLE.metresPerSecond + SHUTTLE.waitSeconds;
				found.push({
					shuttle: {
						a: network.stations[a]!.key,
						b: network.stations[b]!.key,
						metres: distance,
						seconds
					},
					reconnected
				});
			}
		}
		return found.sort(
			(x, y) => y.reconnected - x.reconnected || x.shuttle.metres - y.shuttle.metres
		);
	}

	/**
	 * The `count` shuttles that help most, on top of any already in the scenario:
	 * by stations joined back, then journeys made possible, then least extra time.
	 */
	function suggestShuttles(scenario: Scenario, count = 3): Suggestion[] {
		const closed = assess(scenario, sample);
		return candidates(scenario)
			.slice(0, MAX_SCORED)
			.map(({ shuttle, reconnected }) => ({
				shuttle,
				reconnected,
				found: assess({ ...scenario, shuttles: [...scenario.shuttles, shuttle] }, sample)
			}))
			.filter(
				({ found }) =>
					found.unreachable < closed.unreachable || found.totalAdded < closed.totalAdded
			)
			.sort(
				(x, y) =>
					y.reconnected - x.reconnected ||
					x.found.unreachable - y.found.unreachable ||
					x.found.totalAdded - y.found.totalAdded ||
					x.shuttle.metres - y.shuttle.metres
			)
			.slice(0, count)
			.map(({ shuttle, reconnected, found }) => ({ shuttle, reconnected, after: found.summary }));
	}

	/** Every closed station and link, the one worth reopening first at the top. */
	function reopeningOrder(scenario: Scenario): Reopening[] {
		const without = <T>(list: T[], n: number) => list.filter((_, i) => i !== n);
		const options = [
			...scenario.stations.map((station, n) => ({
				item: { station },
				rest: { ...scenario, stations: without(scenario.stations, n) }
			})),
			...scenario.links.map((link, n) => ({
				item: { link },
				rest: { ...scenario, links: without(scenario.links, n) }
			}))
		];
		return options
			.map(({ item, rest }) => ({ item, found: assess(rest, sample) }))
			.sort(
				(x, y) =>
					x.found.summary.unreachable - y.found.summary.unreachable ||
					x.found.totalAdded - y.found.totalAdded
			)
			.map(({ item, found }) => ({ ...item, after: found.summary }));
	}

	return {
		stations: size,
		impact: (scenario: Scenario = NOTHING_CLOSED) => impact(scenario),
		cutOff,
		suggestShuttles,
		reopeningOrder
	};
}

export type Simulator = ReturnType<typeof createSimulator>;
