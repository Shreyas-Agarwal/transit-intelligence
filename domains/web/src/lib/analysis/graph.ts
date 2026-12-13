/**
 * The station graph of one context as flat arrays, with Dijkstra and connected
 * parts. No DOM and no DuckDB, so it runs in a worker and in tests.
 */

export interface Station {
	key: number;
	lat: number;
	lon: number;
	inside: boolean;
}

export interface Ride {
	source: number;
	target: number;
	seconds: number;
}

/** Walked both ways. */
export type Walk = Ride;

export interface Shuttle {
	a: number;
	b: number;
	metres: number;
	seconds: number;
}

export type Pair = [number, number];

export interface Scenario {
	stations: number[];
	links: Pair[];
	shuttles: Shuttle[];
}

export const NOTHING_CLOSED: Scenario = { stations: [], links: [], shuttles: [] };

/** Arcs by station index, in compressed rows. */
export interface Arcs {
	start: Int32Array;
	to: Int32Array;
	seconds: Float64Array;
}

export interface Graph {
	/** Directed, for journey times. */
	forward: Arcs;
	/** Both ways, for what still hangs together. */
	either: Arcs;
	closed: Uint8Array;
}

export interface Network {
	/** The largest connected part, by ascending key; a station's place is its index. */
	stations: Station[];
	index: Map<number, number>;
	rides: [number, number, number][];
	walks: [number, number, number][];
}

function compress(size: number, arcs: [number, number, number][]): Arcs {
	const start = new Int32Array(size + 1);
	for (const [from] of arcs) start[from + 1]!++;
	for (let i = 0; i < size; i++) start[i + 1]! += start[i]!;
	const next = start.slice(0, size);
	const to = new Int32Array(arcs.length);
	const seconds = new Float64Array(arcs.length);
	for (const [from, target, time] of arcs) {
		const at = next[from]!++;
		to[at] = target;
		seconds[at] = time;
	}
	return { start, to, seconds };
}

const pairId = (a: number, b: number) => (a < b ? `${a}:${b}` : `${b}:${a}`);

/** The graph with the scenario's closures taken out and its shuttles put in. */
export function buildGraph(network: Network, scenario: Scenario = NOTHING_CLOSED): Graph {
	const { index, stations } = network;
	const closed = new Uint8Array(stations.length);
	for (const key of scenario.stations) {
		const at = index.get(key);
		if (at !== undefined) closed[at] = 1;
	}
	const shut = new Set<string>();
	for (const [a, b] of scenario.links) {
		const [i, j] = [index.get(a), index.get(b)];
		if (i !== undefined && j !== undefined) shut.add(pairId(i, j));
	}

	const forward = network.rides.filter(([from, to]) => !shut.has(pairId(from, to)));
	for (const [a, b, time] of network.walks) forward.push([a, b, time], [b, a, time]);
	for (const shuttle of scenario.shuttles) {
		const [a, b] = [index.get(shuttle.a), index.get(shuttle.b)];
		if (a === undefined || b === undefined) continue;
		forward.push([a, b, shuttle.seconds], [b, a, shuttle.seconds]);
	}
	const either = forward.concat(forward.map(([a, b, time]) => [b, a, time]));
	return {
		forward: compress(stations.length, forward),
		either: compress(stations.length, either),
		closed
	};
}

/** Connected parts of what is open: a label per station (-1 closed) and their sizes. */
export function components({ either, closed }: Graph): { label: Int32Array; sizes: number[] } {
	const label = new Int32Array(closed.length).fill(-1);
	const sizes: number[] = [];
	const stack: number[] = [];
	for (let root = 0; root < closed.length; root++) {
		if (closed[root] || label[root]! >= 0) continue;
		const part = sizes.length;
		let size = 0;
		label[root] = part;
		stack.push(root);
		while (stack.length) {
			const v = stack.pop()!;
			size++;
			for (let arc = either.start[v]!; arc < either.start[v + 1]!; arc++) {
				const w = either.to[arc]!;
				if (closed[w] || label[w]! >= 0) continue;
				label[w] = part;
				stack.push(w);
			}
		}
		sizes.push(size);
	}
	return { label, sizes };
}

/** The largest part; of equal ones, the one with the lowest station. */
export function largest(sizes: number[]): number {
	return sizes.reduce((best, size, part) => (size > sizes[best]! ? part : best), 0);
}

/**
 * The stations some ride reaches, as in `resilience.py`: a walk alone adds
 * none, and only the largest connected part is kept.
 */
export function buildNetwork(stations: Station[], rides: Ride[], walks: Walk[]): Network {
	const served = new Set<number>();
	for (const { source, target } of rides) {
		if (source !== target) served.add(source).add(target);
	}
	const assemble = (kept: Station[]): Network => {
		const index = new Map(kept.map((station, i) => [station.key, i]));
		const arcs = (links: Ride[]) =>
			links.flatMap(({ source, target, seconds }): [number, number, number][] => {
				const [a, b] = [index.get(source), index.get(target)];
				return a === undefined || b === undefined || a === b ? [] : [[a, b, seconds]];
			});
		return { stations: kept, index, rides: arcs(rides), walks: arcs(walks) };
	};
	const all = assemble(stations.filter((s) => served.has(s.key)).sort((x, y) => x.key - y.key));
	const { label, sizes } = components(buildGraph(all));
	const main = largest(sizes);
	return assemble(all.stations.filter((_, i) => label[i] === main));
}

/** Seconds from `source` to every station; `Infinity` where there is no way. */
export function shortestTimes({ forward, closed }: Graph, source: number): Float64Array {
	const best = new Float64Array(closed.length).fill(Infinity);
	if (closed[source]) return best;
	// A binary heap of (time, station); an outdated entry is skipped when it surfaces.
	const times: number[] = [0];
	const nodes: number[] = [source];
	best[source] = 0;

	const push = (time: number, node: number) => {
		let at = times.length;
		while (at > 0) {
			const up = (at - 1) >> 1;
			if (times[up]! <= time) break;
			times[at] = times[up]!;
			nodes[at] = nodes[up]!;
			at = up;
		}
		times[at] = time;
		nodes[at] = node;
	};
	const pop = () => {
		const time = times.pop()!;
		const node = nodes.pop()!;
		if (!times.length) return;
		let at = 0;
		for (;;) {
			let child = 2 * at + 1;
			if (child >= times.length) break;
			if (child + 1 < times.length && times[child + 1]! < times[child]!) child++;
			if (times[child]! >= time) break;
			times[at] = times[child]!;
			nodes[at] = nodes[child]!;
			at = child;
		}
		times[at] = time;
		nodes[at] = node;
	};

	while (times.length) {
		const time = times[0]!;
		const v = nodes[0]!;
		pop();
		if (time > best[v]!) continue;
		for (let arc = forward.start[v]!; arc < forward.start[v + 1]!; arc++) {
			const w = forward.to[arc]!;
			const next = time + forward.seconds[arc]!;
			if (closed[w] || next >= best[w]!) continue;
			best[w] = next;
			push(next, w);
		}
	}
	return best;
}
