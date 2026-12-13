/** One cascade, as the page shows it. */
import { NONE, type Timetable } from './cascade.ts';

/** Lateness below this is within the precision of a timetable kept in minutes. */
export const NOTICEABLE_S = 60;
/** The width of one bar of the timeline. */
export const SLOT_S = 300;

/**
 * How many vehicles lie between a delay and the held one: 0 is the held vehicle
 * itself, 1 a secondary delay, 2 a tertiary one, 3 anything further on.
 */
export type Level = 0 | 1 | 2 | 3;
const level = (order: number) => Math.min(order, 3) as Level;

export interface HeldUp {
	trip: number;
	worstSeconds: number;
	/** Queued behind the vehicle ahead, rather than waiting for a platform. */
	queued: boolean;
	/** When and where it was first late. */
	from: number;
	station: number;
	level: Level;
	/** The trip that held it up, or `NONE`. */
	behind: number;
}

/** A late arrival of another trip. */
export interface Arrival {
	at: number;
	trip: number;
	station: number;
	seconds: number;
	level: Level;
}

/** A stretch a vehicle, the held one included, ran late over. */
export interface Stretch {
	from: number;
	to: number;
	at: number;
	level: Level;
}

export interface Summary {
	/** Other trips at least a minute late: nearest the held one first, then the latest. */
	trips: HeldUp[];
	/** The worst lateness of each of those, added up. */
	totalSeconds: number;
	/** The last late arrival of another trip. */
	until: number | null;
	arrivals: Arrival[];
	stretches: Stretch[];
}

export function summarise(
	table: Timetable,
	station: Int32Array,
	held: number,
	delayS: number
): Summary {
	const own = table.trip[held]!;
	const trips = new Map<number, HeldUp & { behindS: number; waitingS: number }>();
	const arrivals: Arrival[] = [];
	const stretches: Stretch[] = [];
	let until: number | null = null;
	// How each late call came to be late, causes before what they cause.
	const causes = new Map<number, { order: number; behind: number }>();

	for (const entry of table.simulate(held, delayS)) {
		const i = entry.call;
		const trip = table.trip[i]!;
		const behind = Math.max(entry.arrival - table.arrival[i]!, 0);

		// Lateness is carried along by the vehicle, unless what it has just waited
		// for another one is the larger part of it.
		const carried = causes.get(table.previous[i]!);
		const other = entry.by === NONE || table.trip[entry.by] === trip ? NONE : entry.by;
		let cause = carried ?? { order: trip === own ? 0 : 1, behind: NONE };
		if (
			trip !== own &&
			other !== NONE &&
			(!carried || 2 * (entry.waited + entry.queued) > behind)
		) {
			const order = causes.get(other)?.order;
			if (order !== undefined) cause = { order: order + 1, behind: table.trip[other]! };
			else if (!carried) cause = { order: 1, behind: table.trip[other]! };
		}
		causes.set(i, cause);

		if (behind >= NOTICEABLE_S && i > 0 && table.trip[i - 1] === trip) {
			const [from, to] = [station[i - 1]!, station[i]!];
			stretches.push({ from, to, at: entry.arrival, level: level(cause.order) });
		}
		if (trip === own) continue;

		let found = trips.get(trip);
		if (!found) {
			found = {
				trip,
				worstSeconds: 0,
				queued: false,
				from: Infinity,
				station: station[i]!,
				level: level(cause.order),
				behind: cause.behind,
				behindS: 0,
				waitingS: 0
			};
			trips.set(trip, found);
		}
		const worst = Math.max(behind, entry.departure - table.departure[i]!);
		found.worstSeconds = Math.max(found.worstSeconds, worst);
		found.behindS += entry.queued;
		found.waitingS += entry.waited;
		if (worst >= NOTICEABLE_S && entry.arrival < found.from) {
			found.from = entry.arrival;
			found.station = station[i]!;
			found.level = level(cause.order);
			found.behind = cause.behind;
		}
		if (behind >= NOTICEABLE_S) {
			const at = entry.arrival;
			const found = { at, trip, station: station[i]!, seconds: behind, level: level(cause.order) };
			arrivals.push(found);
			until = Math.max(until ?? 0, entry.arrival);
		}
	}

	const late = [...trips.values()]
		.filter((t) => t.worstSeconds >= NOTICEABLE_S)
		.sort((a, b) => a.level - b.level || b.worstSeconds - a.worstSeconds || a.from - b.from)
		.map(({ behindS, waitingS, ...t }) => ({ ...t, queued: behindS >= waitingS }));
	return {
		trips: late,
		totalSeconds: late.reduce((sum, t) => sum + t.worstSeconds, 0),
		until,
		arrivals,
		stretches
	};
}

/** Lateness arriving at each station by `time`, all trips added. */
export function lateByStation(arrivals: Arrival[], time: number) {
	const totals = new Map<number, number>();
	for (const a of arrivals) {
		if (a.at <= time) totals.set(a.station, (totals.get(a.station) ?? 0) + a.seconds);
	}
	return totals;
}

/** How many other trips arrive late in each slot, from the slot of `start`. */
export function timeline(arrivals: Arrival[], start: number, end: number) {
	const first = Math.floor(start / SLOT_S) * SLOT_S;
	const slots = Array.from(
		{ length: Math.floor((Math.max(end, start) - first) / SLOT_S) + 1 },
		(_, k) => ({ at: first + k * SLOT_S, trips: new Map<number, Level>() })
	);
	for (const a of arrivals) slots[Math.floor((a.at - first) / SLOT_S)]?.trips.set(a.trip, a.level);
	return slots.map(({ at, trips }) => {
		const levels = [0, 0, 0, 0];
		for (const l of trips.values()) levels[l]!++;
		return { at, trips: trips.size, levels };
	});
}
