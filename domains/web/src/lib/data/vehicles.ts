/**
 * A day of scheduled trips, and where each vehicle is at a moment.
 * Times are seconds from midnight.
 */
import { get } from './api';

export interface VehicleLine {
	mode: string;
	line: string;
	operator: string | null;
}

export interface VehicleTrip {
	line: number;
	headsign: string;
	stops: number[];
	arrivals: number[];
	departures: number[];
}

export interface Day {
	date: string;
	timetable: string;
	stations: { name: string; lon: number; lat: number }[];
	lines: VehicleLine[];
	trips: VehicleTrip[];
}

export function loadDay(city: string, date: string): Promise<Day> {
	return get(`/api/vehicles?${new URLSearchParams({ city, date })}`);
}

export interface Vehicle {
	trip: number;
	line: number;
	lon: number;
	lat: number;
	/** The station it is standing at, or else heading to. */
	next: number;
	standing: boolean;
}

/** `null` before the first departure and after the last arrival. */
export function positionOf(day: Day, index: number, time: number): Vehicle | null {
	const trip = day.trips[index]!;
	const { stops, arrivals, departures } = trip;
	const last = stops.length - 1;
	if (time < arrivals[0]! || time > departures[last]!) return null;
	// The last call it has reached.
	let low = 0;
	let high = last;
	while (low < high) {
		const middle = (low + high + 1) >> 1;
		if (arrivals[middle]! <= time) low = middle;
		else high = middle - 1;
	}
	const here = day.stations[stops[low]!]!;
	const at = { trip: index, line: trip.line };
	if (time <= departures[low]! || low === last) {
		return { ...at, lon: here.lon, lat: here.lat, next: stops[low]!, standing: true };
	}
	// Straight between the stations, as the map draws the link (ADR 0017).
	const there = day.stations[stops[low + 1]!]!;
	const share = (time - departures[low]!) / (arrivals[low + 1]! - departures[low]!);
	return {
		...at,
		lon: here.lon + (there.lon - here.lon) * share,
		lat: here.lat + (there.lat - here.lat) * share,
		next: stops[low + 1]!,
		standing: false
	};
}

export interface Selection {
	/** A mode, or `all`. */
	mode: string;
	/** An index into `Day.lines`, or `null` for every line. */
	line: number | null;
}

/** The trips the selection covers, as indices into `Day.trips`. */
export function selectTrips(day: Day, { mode, line }: Selection): number[] {
	const wanted = day.lines.map(
		(l, i) => (line === null || i === line) && (mode === 'all' || l.mode === mode)
	);
	return day.trips.flatMap((trip, i) => (wanted[trip.line] ? [i] : []));
}

export function vehiclesAt(day: Day, trips: number[], time: number): Vehicle[] {
	const found: Vehicle[] = [];
	for (const index of trips) {
		const vehicle = positionOf(day, index, time);
		if (vehicle) found.push(vehicle);
	}
	return found;
}

/** As in the comparison (ADR 0019): rarer than this is a depot run or the like. */
export const REGULAR_SHARE = 0.1;

/** Each link at least `share` of the trips run over, once, whatever the direction. */
export function tracks(day: Day, trips: number[], share = 0): [number, number][][] {
	const used = new Map<number, { ends: [number, number]; trips: Set<number> }>();
	for (const index of trips) {
		const { stops } = day.trips[index]!;
		for (let i = 1; i < stops.length; i++) {
			const [a, b] = [stops[i - 1]!, stops[i]!];
			if (a === b) continue;
			const id = Math.min(a, b) * day.stations.length + Math.max(a, b);
			let link = used.get(id);
			if (!link) used.set(id, (link = { ends: [a, b], trips: new Set() }));
			link.trips.add(index);
		}
	}
	return [...used.values()]
		.filter((link) => link.trips.size >= trips.length * share)
		.map((link) =>
			link.ends.map((end): [number, number] => [day.stations[end]!.lon, day.stations[end]!.lat])
		);
}

/** The stations at least `share` of the trips call at, the most used first. */
export function regularStops(day: Day, trips: number[], share = REGULAR_SHARE): Day['stations'] {
	const calls = new Map<number, number>();
	for (const index of trips) {
		for (const stop of new Set(day.trips[index]!.stops)) {
			calls.set(stop, (calls.get(stop) ?? 0) + 1);
		}
	}
	return [...calls]
		.filter(([, count]) => count >= trips.length * share)
		.sort((a, b) => b[1] - a[1])
		.map(([stop]) => day.stations[stop]!);
}

export const DAY_SECONDS = 86_400;

/**
 * When a standing vehicle leaves, or a moving one gets to its next station.
 */
export function nextTime(trip: VehicleTrip, time: number, standing: boolean): number {
	const times = standing ? trip.departures : trip.arrivals;
	return times.find((t) => t >= time) ?? times.at(-1)!;
}

/** Moves the clock on by real milliseconds at `speed`; it stops at midnight. */
export function advance(time: number, milliseconds: number, speed: number): number {
	return Math.min(DAY_SECONDS, time + (milliseconds / 1000) * speed);
}

export function timeOfDay(seconds: number): string {
	const whole = Math.floor(seconds);
	return [whole / 3600, (whole / 60) % 60, whole % 60]
		.map((part) => String(Math.floor(part)).padStart(2, '0'))
		.join(':');
}
