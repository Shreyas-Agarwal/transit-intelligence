/**
 * Who else runs late when one trip is held. A port of
 * `ingestion/transform/cascade.py`, which holds the rules; both are tested
 * against the same cases.
 */

export const NONE = -1;

/** In seconds; the names are those of the export. */
export interface Assumptions {
	occupancy_s: number;
	clearance_s: number;
	min_dwell_s: number;
	min_layover_s: number;
	headway_s: number;
}

/** One entry per call, sorted by trip and then by order within the trip. */
export interface Calls {
	trip: Int32Array;
	/** `NONE` where conflicts are ignored. */
	platform: Int32Array;
	/** The stretch ending at the call, or `NONE` where vehicles may pass. */
	lane: Int32Array;
	arrival: Int32Array;
	departure: Int32Array;
}

/** A call that did not happen as scheduled. */
export interface Late {
	call: number;
	arrival: number;
	departure: number;
	/** Time spent waiting outside for the platform. */
	waited: number;
	/** Time lost behind the vehicle ahead in the lane. */
	queued: number;
	/** The call of the vehicle that caused the longer of those waits, or `NONE`.
	 * Only the page needs it, so the Python simulation does not report it. */
	by: number;
}

interface Event {
	ready: number;
	scheduled: number;
	call: number;
	/** An on-time vehicle of the schedule, rather than a late one. */
	onTime: boolean;
}

const before = (a: Event, b: Event) =>
	a.ready - b.ready ||
	a.scheduled - b.scheduled ||
	a.call - b.call ||
	Number(a.onTime) - Number(b.onTime);

/** A binary heap, smallest first. */
class Heap<T> {
	private items: T[] = [];
	constructor(private compare: (a: T, b: T) => number) {}

	get size() {
		return this.items.length;
	}
	peek(): T | undefined {
		return this.items[0];
	}
	push(item: T): void {
		const items = this.items;
		let at = items.length;
		items.push(item);
		while (at > 0) {
			const parent = (at - 1) >> 1;
			if (this.compare(items[parent]!, item) <= 0) break;
			items[at] = items[parent]!;
			at = parent;
		}
		items[at] = item;
	}
	pop(): T | undefined {
		const items = this.items;
		const top = items[0];
		const last = items.pop();
		if (items.length && last !== undefined) {
			let at = 0;
			for (;;) {
				let child = 2 * at + 1;
				if (child >= items.length) break;
				if (child + 1 < items.length && this.compare(items[child + 1]!, items[child]!) < 0) child++;
				if (this.compare(last, items[child]!) <= 0) break;
				items[at] = items[child]!;
				at = child;
			}
			items[at] = last;
		}
		return top;
	}
}

const released = (start: number, departure: number, a: Assumptions) =>
	Math.max(departure, start + a.occupancy_s) + a.clearance_s;

const push = <K, V>(map: Map<K, V[]>, key: K, value: V) => {
	const list = map.get(key);
	if (list) list.push(value);
	else map.set(key, [value]);
};

export type Timetable = ReturnType<typeof createTimetable>;

/** `nextTrip` is, per trip, the trip the same vehicle runs next, or `NONE`. */
export function createTimetable(calls: Calls, nextTrip: Int32Array, assumptions: Assumptions) {
	const { trip, platform, departure } = calls;
	const length = trip.length;
	const arrival = calls.arrival.slice();

	const first: number[] = [];
	const last: number[] = [];
	for (let i = 0; i < length; i++) {
		first[trip[i]!] ??= i;
		last[trip[i]!] = i;
	}

	// The first call of a block's next trip, by the last call of the one before.
	const successor = new Map<number, number>();
	nextTrip.forEach((following, from) => {
		const [end, start] = [last[from], first[following]];
		// A block whose trips overlap on paper is not the same vehicle in order.
		if (following === NONE || end === undefined || start === undefined) return;
		if (departure[start]! >= calls.arrival[end]!) successor.set(end, start);
	});
	// The vehicle is still on its first trip until then.
	for (const i of successor.values()) arrival[i] = departure[i]!;

	const previous = new Int32Array(length).fill(NONE);
	for (let i = 1; i < length; i++) if (trip[i - 1] === trip[i]) previous[i] = i - 1;
	for (const [from, to] of successor) previous[to] = from;

	const byArrival = (a: number, b: number) => arrival[a]! - arrival[b]! || a - b;

	// The vehicle ahead in the lane, and those directly behind.
	const ahead = new Int32Array(length).fill(NONE);
	const behind = new Map<number, number[]>();
	const lanes = new Map<number, number[]>();
	for (let i = 0; i < length; i++) if (calls.lane[i] !== NONE) push(lanes, calls.lane[i]!, i);
	for (const indices of lanes.values()) {
		indices.sort(byArrival);
		let leader = NONE;
		let latest = NONE;
		for (const i of indices) {
			if (latest !== NONE && arrival[latest]! < arrival[i]!) leader = latest;
			if (leader !== NONE) {
				ahead[i] = leader;
				push(behind, leader, i);
			}
			latest = i;
		}
	}

	// A platform holds as many vehicles as the timetable ever puts there at once.
	const order = new Map<number, number[]>();
	for (let i = 0; i < length; i++) if (platform[i] !== NONE) push(order, platform[i]!, i);
	const position = new Int32Array(length);
	const capacity = new Map<number, number>();
	let longestStay = 0;
	for (const [id, indices] of order) {
		indices.sort(byArrival);
		const busy = new Heap<number>((a, b) => a - b);
		let peak = 0;
		indices.forEach((i, rank) => {
			position[i] = rank;
			const free = released(arrival[i]!, departure[i]!, assumptions);
			longestStay = Math.max(longestStay, free - arrival[i]!);
			while (busy.size && busy.peek()! <= arrival[i]!) busy.pop();
			busy.push(free);
			peak = Math.max(peak, busy.size);
		});
		capacity.set(id, peak);
	}

	/** When a vehicle that took call `i` at `start` is ready to go. */
	const leaves = (i: number, start: number) => {
		const stay = departure[i]! - arrival[i]!;
		return Math.max(departure[i]!, start + Math.min(stay, assumptions.min_dwell_s));
	};

	/** The call that runs late after call `i`, and when the vehicle gets there. */
	const onward = (i: number, start: number, left: number): [number, number] | null => {
		let following = i + 1;
		if (following < length && trip[following] === trip[i]) {
			if (left <= departure[i]!) return null;
			return [following, left + arrival[following]! - departure[i]!];
		}
		const next = successor.get(i);
		if (next === undefined) return null;
		following = next;
		const layover = departure[following]! - arrival[i]!;
		const free = start + Math.min(layover, assumptions.min_layover_s);
		return free > departure[following]! ? [following, free] : null;
	};

	/** The earliest call `i` can arrive behind `leader`. */
	const closest = (leader: number, i: number, leaderStart: number) =>
		leaderStart + Math.min(assumptions.headway_s, arrival[i]! - arrival[leader]!);

	/** The calls that run late after call `i`, and the earliest each can arrive. */
	const heldUp = (i: number, start: number, left: number) => {
		const next = onward(i, start, left);
		const held = next === null ? [] : [next];
		for (const j of behind.get(i) ?? []) {
			const earliest = closest(i, j, start);
			if (earliest > arrival[j]!) held.push([j, earliest]);
		}
		return held;
	};

	/** Every call that changes when the departure of call `held` is `delayS` late. */
	function simulate(held: number, delayS: number): Late[] {
		const queue = new Heap<Event>(before);
		// Calls known to run late, with the earliest they can arrive.
		const offSchedule = new Map<number, number>();
		const done = new Map<number, { start: number; left: number }>();
		const waiting = new Map<number, Event[]>();
		// Platforms taken over: when each occupant leaves, and until when they can
		// differ from the timetable. While one is being read from the schedule, its
		// next on-time vehicle is in the queue.
		const busy = new Map<number, Heap<[number, number]>>();
		// The last call off the timetable at each platform.
		const lastLate = new Map<number, number>();
		const dirtyUntil = new Map<number, number>();
		const reading = new Set<number>();
		const stoppedAt = new Map<number, number>();
		const late: Late[] = [];

		// A late vehicle is not at its later stops on time either, nor is one stuck
		// behind it. Say so now, before those platforms are read past them.
		const foresee = (from: number, at: number) => {
			const found: [number, number][] = [[from, at]];
			while (found.length) {
				const [i, earliest] = found.pop()!;
				const known = offSchedule.get(i);
				if (known !== undefined && earliest <= known) continue;
				if (known === undefined) {
					queue.push({ ready: arrival[i]!, scheduled: arrival[i]!, call: i, onTime: false });
				}
				offSchedule.set(i, earliest);
				const left = leaves(i, earliest) + (i === held ? delayS : 0);
				found.push(...(heldUp(i, earliest, left) as [number, number][]));
			}
		};

		const followSchedule = (p: number, from: number) => {
			const indices = order.get(p)!;
			let rank = from;
			while (rank < indices.length && offSchedule.has(indices[rank]!)) rank++;
			const i = indices[rank];
			if (i !== undefined && arrival[i]! < dirtyUntil.get(p)!) {
				queue.push({ ready: arrival[i]!, scheduled: arrival[i]!, call: i, onTime: true });
			} else {
				reading.delete(p);
				stoppedAt.set(p, rank);
			}
		};

		/** Fills a platform from the schedule; returns where to carry on from. */
		const takeOver = (p: number, event: Event) => {
			const indices = order.get(p)!;
			const { ready } = event;
			let low = 0;
			let high = indices.length;
			while (low < high) {
				const middle = (low + high) >> 1;
				const i = indices[middle]!;
				const earlier = arrival[i]! - ready || arrival[i]! - event.scheduled || i - event.call;
				if (earlier < 0) low = middle + 1;
				else high = middle;
			}
			const occupants = new Heap<[number, number]>((a, b) => a[0] - b[0]);
			for (let rank = low - 1; rank >= 0; rank--) {
				const i = indices[rank]!;
				if (arrival[i]! < ready - longestStay) break;
				const free = released(arrival[i]!, departure[i]!, assumptions);
				if (free > ready && !offSchedule.has(i)) occupants.push([free, i]);
			}
			busy.set(p, occupants);
			dirtyUntil.set(p, ready);
			return low;
		};

		foresee(held, arrival[held]!);

		while (queue.size) {
			const event = queue.pop()!;
			const { ready, call: i, onTime } = event;
			const p = platform[i]!;
			const chain = previous[i]!;
			const leader = ahead[i]!;
			let queued = 0;
			if (onTime) {
				if (offSchedule.has(i)) {
					followSchedule(p, position[i]! + 1);
					continue;
				}
			} else {
				// Wait until whatever this call depends on has happened.
				const pending = [chain, leader].find((q) => offSchedule.has(q) && !done.has(q));
				if (pending !== undefined) {
					push(waiting, pending, event);
					continue;
				}
				let own = arrival[i]!;
				const chained = done.get(chain);
				if (chained) {
					const next = onward(chain, chained.start, chained.left);
					if (next) own = Math.max(own, next[1]);
				}
				const led = done.get(leader);
				const required = led ? Math.max(own, closest(leader, i, led.start)) : own;
				if (required > ready) {
					queue.push({ ...event, ready: required });
					continue;
				}
				queued = required - own;
			}

			let start = ready;
			let blocker = NONE;
			let resume: number | undefined;
			if (p !== NONE) {
				if (!reading.has(p) && !onTime) {
					// A late vehicle still standing there is not in the schedule, so
					// keep what is known until it has gone.
					resume = ready < (dirtyUntil.get(p) ?? 0) ? stoppedAt.get(p)! : takeOver(p, event);
					reading.add(p);
				}
				const occupants = busy.get(p)!;
				while (occupants.size && occupants.peek()![0] <= ready) occupants.pop();
				if (occupants.size >= capacity.get(p)!) {
					[start, blocker] = occupants.pop()!;
					// An on-time vehicle is only in the way because a late one moved it.
					if (!done.has(blocker)) blocker = lastLate.get(p) ?? NONE;
				}
			}

			const left = leaves(i, start) + (i === held ? delayS : 0);
			const differs = start !== arrival[i] || left !== departure[i];

			if (p !== NONE) {
				const free = released(start, left, assumptions);
				busy.get(p)!.push([free, i]);
				if (differs) {
					dirtyUntil.set(p, Math.max(dirtyUntil.get(p)!, free));
					lastLate.set(p, i);
				}
			}

			if (differs) {
				const waited = start - ready;
				const by = waited > queued ? blocker : queued > 0 ? leader : NONE;
				late.push({ call: i, arrival: start, departure: left, waited, queued, by });
				done.set(i, { start, left });
				for (const [j, earliest] of heldUp(i, start, left) as [number, number][]) {
					foresee(j, earliest);
				}
				for (const parked of waiting.get(i) ?? []) queue.push(parked);
				waiting.delete(i);
			}

			if (p !== NONE) {
				if (onTime) followSchedule(p, position[i]! + 1);
				else if (resume !== undefined) followSchedule(p, resume);
			}
		}
		return late;
	}

	return { length, trip, platform, arrival, departure, previous, capacity, simulate };
}
