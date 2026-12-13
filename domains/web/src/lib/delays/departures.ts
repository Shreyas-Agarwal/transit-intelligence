/** The departures a trip can be held at, found by line, stop and time. */
import { NONE, type Calls } from './cascade.ts';

export interface Trips {
	line: string[];
	mode: string[];
	headsign: string[];
}

export interface Line {
	id: string;
	line: string;
	mode: string;
	headsign: string;
}

export interface Departure {
	call: number;
	time: number;
}

/** `06:05`; times after midnight run on past 24 in the data. */
export function clock(seconds: number): string {
	const two = (n: number) => String(n).padStart(2, '0');
	return `${two(Math.floor(seconds / 3600) % 24)}:${two(Math.floor(seconds / 60) % 60)}`;
}

const lineId = (trips: Trips, trip: number) =>
	`${trips.mode[trip]}|${trips.line[trip]}|${trips.headsign[trip]}`;

/**
 * `inside` says which stations are in the region. A vehicle can be held where
 * it leaves one of them for another stop.
 */
export function departureIndex(calls: Calls, station: Int32Array, trips: Trips, inside: boolean[]) {
	const holdable = (i: number) =>
		calls.platform[i] !== NONE &&
		inside[station[i]!]! &&
		i + 1 < calls.trip.length &&
		calls.trip[i + 1] === calls.trip[i];

	/** Line and direction, to its stations, to the calls there. */
	const lines = new Map<string, Map<number, Departure[]>>();
	const names = new Map<string, Line>();
	const stations = new Map<number, Departure[]>();
	for (let i = 0; i < calls.trip.length; i++) {
		if (!holdable(i)) continue;
		const trip = calls.trip[i]!;
		const id = lineId(trips, trip);
		let stops = lines.get(id);
		if (!stops) {
			stops = new Map();
			lines.set(id, stops);
			names.set(id, {
				id,
				line: trips.line[trip]!,
				mode: trips.mode[trip]!,
				headsign: trips.headsign[trip]!
			});
		}
		const departure = { call: i, time: calls.departure[i]! };
		const at = station[i]!;
		if (stops.has(at)) stops.get(at)!.push(departure);
		else stops.set(at, [departure]);
		if (stations.has(at)) stations.get(at)!.push(departure);
		else stations.set(at, [departure]);
	}
	const byTime = (a: Departure, b: Departure) => a.time - b.time || a.call - b.call;
	for (const stops of lines.values()) for (const list of stops.values()) list.sort(byTime);
	for (const list of stations.values()) list.sort(byTime);

	const natural = new Intl.Collator('en', { numeric: true });
	return {
		lines: [...names.values()].sort(
			(a, b) => natural.compare(a.line, b.line) || natural.compare(a.headsign, b.headsign)
		),
		/** The stations a line can be held at, in no particular order. */
		stops: (id: string) => [...(lines.get(id)?.keys() ?? [])],
		departures: (id: string, at: number) => lines.get(id)?.get(at) ?? [],
		/** Everything that can be held at a station. */
		at: (at: number) => stations.get(at) ?? [],
		lineOf: (call: number) => lineId(trips, calls.trip[call]!)
	};
}

/** The first departure at or after `time`, or the last there is. */
export function next(departures: Departure[], time: number): Departure | undefined {
	return departures.find((d) => d.time >= time) ?? departures.at(-1);
}
