/**
 * Two days compared (ADR 0019): what the API answers, and what the page and
 * the map make of it.
 */

import { get } from './api';

export const STATUSES = [
	'removed',
	'added',
	'route_changed',
	'schedule_changed',
	'unchanged'
] as const;
export type Status = (typeof STATUSES)[number];

export const STATUS_LABELS: Record<Status, string> = {
	added: 'Added',
	removed: 'Removed',
	route_changed: 'Route changed',
	schedule_changed: 'Times changed',
	unchanged: 'Unchanged'
};

export interface TimetableInfo {
	version: string;
	first_date: string;
	last_date: string;
}

export interface DaySummary {
	trips: number;
	/** Seconds from the start of the service day; can pass 24 h. */
	first_departure: number | null;
	last_departure: number | null;
	/** Trips that leave the line's regular route. */
	off_route: number;
}

export interface ComparedLine {
	id: string;
	mode: string;
	line: string;
	operator: string | null;
	status: Status;
	old: DaySummary;
	new: DaySummary;
	runs_removed: number;
	runs_added: number;
	stations_lost: number[];
	stations_gained: number[];
	segments_lost: [number, number][];
	segments_gained: [number, number][];
	segments_kept: [number, number][];
}

export interface Comparison {
	old: { date: string; timetable: string; trips: number };
	new: { date: string; timetable: string; trips: number };
	stations: { name: string; lon: number | null; lat: number | null }[];
	lines: ComparedLine[];
}

export function loadTimetables(): Promise<TimetableInfo[]> {
	return get('/api/timetables');
}

export interface Request {
	old: string;
	new: string;
	/** Empty for the newest publication covering the date. */
	oldTimetable: string;
	newTimetable: string;
}

export function loadComparison(city: string, request: Request): Promise<Comparison> {
	const query = new URLSearchParams({ city, old: request.old, new: request.new });
	if (request.oldTimetable) query.set('old_timetable', request.oldTimetable);
	if (request.newTimetable) query.set('new_timetable', request.newTimetable);
	return get(`/api/compare?${query}`);
}

const DAY = 86_400_000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);

export function weekday(date: string): string {
	return new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(
		new Date(date)
	);
}

/**
 * The last Wednesday up to today and the one after, moved back if the timetable
 * ends sooner. Wednesdays avoid comparing a weekend with a working day.
 */
export function defaultDates(today: string, last: string): { old: string; new: string } {
	const wednesdayUpTo = (date: string) => {
		const time = Date.parse(date);
		return time - ((new Date(time).getUTCDay() + 4) % 7) * DAY;
	};
	const newer = Math.min(wednesdayUpTo(today) + 7 * DAY, wednesdayUpTo(last));
	return { old: iso(newer - 7 * DAY), new: iso(newer) };
}

export function clock(seconds: number | null): string {
	if (seconds === null) return '–';
	const hours = Math.floor(seconds / 3600);
	const minutes = Math.floor((seconds % 3600) / 60);
	const text = `${String(hours % 24).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`;
	return hours >= 24 ? `${text} next day` : text;
}

/** `changed` is a line whose route changed; `retimed`, one whose times alone did. */
export type SegmentState = 'added' | 'removed' | 'changed' | 'retimed' | 'same';

export interface DiffSegment {
	coordinates: [number, number][];
	state: SegmentState;
	names: [string, string];
	/** Lines drawn in this colour here. */
	lines: string[];
	/** Whether any line still runs here regularly on the later day. */
	served: boolean;
	/** Where it sits beside the other colours on the same link; 0 is the middle. */
	lane: number;
}

export interface DiffStop {
	name: string;
	lon: number;
	lat: number;
	state: 'added' | 'removed';
}

/** A line's number, written on the map where it was added, removed or moved. */
export interface DiffBadge {
	line: string;
	state: 'added' | 'removed' | 'changed';
	lon: number;
	lat: number;
}

export interface Diff {
	badges: DiffBadge[];
	segments: DiffSegment[];
	stops: DiffStop[];
	/** What to zoom to: set when one line is picked out. */
	focus: [number, number][] | null;
	/** Whether one line is picked out, so colours mean gained and lost. */
	picked: boolean;
}

export interface View {
	mode: string;
	statuses: ReadonlySet<Status>;
	selected: string | null;
}

export function visibleLines(comparison: Comparison, view: View): ComparedLine[] {
	return comparison.lines
		.filter((l) => view.mode === 'all' || l.mode === view.mode)
		.filter((l) => view.statuses.has(l.status))
		.sort((a, b) => STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status));
}

interface Tally {
	ends: [number, number];
	old: boolean;
	new: boolean;
	lines: Record<SegmentState, Set<string>>;
}

const LINE_STATE: Record<Status, SegmentState> = {
	added: 'added',
	removed: 'removed',
	route_changed: 'changed',
	schedule_changed: 'retimed',
	unchanged: 'same'
};

/** Side by side order on a shared link. */
const LANES = ['removed', 'added', 'changed', 'retimed'] as const;

/**
 * The segments to draw. A listed line is drawn in the colour of its own status,
 * whatever else shares the track; where statuses meet they run side by side.
 * With a line selected, its links show what it gained, lost and kept instead.
 */
export function buildDiff(comparison: Comparison, view: View): Diff {
	const inMode = comparison.lines.filter((l) => view.mode === 'all' || l.mode === view.mode);
	const listed = new Set(visibleLines(comparison, view));
	const selected = inMode.find((l) => l.id === view.selected) ?? null;
	const tallies = new Map<string, Tally>();
	const tally = (ends: [number, number]) => {
		const id = ends.join(':');
		let found = tallies.get(id);
		if (!found) {
			const lines = {
				added: new Set(),
				removed: new Set(),
				changed: new Set(),
				retimed: new Set(),
				same: new Set()
			};
			found = { ends, old: false, new: false, lines: lines as Tally['lines'] };
			tallies.set(id, found);
		}
		return found;
	};
	for (const line of inMode) {
		const groups = [
			[line.segments_lost, true, false],
			[line.segments_gained, false, true],
			[line.segments_kept, true, true]
		] as const;
		for (const [segments, old, now] of groups) {
			for (const ends of segments) {
				const t = tally(ends);
				t.old ||= old;
				t.new ||= now;
				if (listed.has(line)) t.lines[LINE_STATE[line.status]].add(line.line);
			}
		}
	}

	const own = new Map<string, SegmentState>();
	if (selected) {
		const kept = LINE_STATE[selected.status] === 'same' ? 'same' : 'changed';
		for (const ends of selected.segments_kept) own.set(ends.join(':'), kept);
		for (const ends of selected.segments_lost) own.set(ends.join(':'), 'removed');
		for (const ends of selected.segments_gained) own.set(ends.join(':'), 'added');
	}

	const segments: DiffSegment[] = [];
	const focus: [number, number][] = [];
	for (const [id, t] of tallies) {
		const a = comparison.stations[t.ends[0]];
		const b = comparison.stations[t.ends[1]];
		if (!a || !b || a.lon === null || a.lat === null || b.lon === null || b.lat === null) continue;
		let coordinates: [number, number][] = [
			[a.lon, a.lat],
			[b.lon, b.lat]
		];
		// One compass direction for all, so a lane keeps its side along a corridor.
		if (b.lon - a.lon + 0.35 * (b.lat - a.lat) < 0) coordinates = coordinates.reverse();
		const shared = { coordinates, names: [a.name, b.name] as [string, string], served: t.new };

		const mine = own.get(id);
		if (mine) {
			focus.push(...coordinates);
			const lines = selected ? [selected.line] : [];
			segments.push({ ...shared, state: mine, lines, lane: 0 });
			continue;
		}
		const states = selected ? [] : LANES.filter((state) => t.lines[state].size);
		states.forEach((state, i) => {
			const lane = i - (states.length - 1) / 2;
			segments.push({ ...shared, state, lines: [...t.lines[state]], lane });
		});
		// The rest of the network, as it is on the later day.
		if (!states.length && t.new) {
			segments.push({ ...shared, state: 'same', lines: [], lane: 0 });
		}
	}

	const stops: DiffStop[] = [];
	if (selected) {
		const groups = [
			[selected.stations_gained, 'added'],
			[selected.stations_lost, 'removed']
		] as const;
		for (const [ids, state] of groups) {
			for (const id of ids) {
				const s = comparison.stations[id];
				if (s && s.lon !== null && s.lat !== null) {
					stops.push({ name: s.name, lon: s.lon, lat: s.lat, state });
				}
			}
		}
	}
	const badges: DiffBadge[] = [];
	for (const line of visibleLines(comparison, view)) {
		if (selected && line !== selected) continue;
		const state = LINE_STATE[line.status];
		if (state !== 'added' && state !== 'removed' && state !== 'changed') continue;
		// On what is new about it: the links it gained, else those it lost.
		const links = [line.segments_gained, line.segments_lost, line.segments_kept].find(
			(l) => l.length
		);
		const [a, b] = (links?.[Math.floor(links.length / 2)] ?? []).map((i) => comparison.stations[i]);
		if (!a || !b || a.lon === null || a.lat === null || b.lon === null || b.lat === null) continue;
		badges.push({ line: line.line, state, lon: (a.lon + b.lon) / 2, lat: (a.lat + b.lat) / 2 });
	}
	const picked = selected !== null;
	return { badges, segments, stops, focus: focus.length ? focus : null, picked };
}
