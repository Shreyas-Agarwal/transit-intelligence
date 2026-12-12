/**
 * Two days compared (ADR 0019): what the API answers, and what the page and
 * the map make of it.
 */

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

/** A second cue besides colour. */
export const STATUS_MARKS: Record<Status, string> = {
	added: '+',
	removed: '−',
	route_changed: '↝',
	schedule_changed: '~',
	unchanged: '='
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

async function get<T>(path: string): Promise<T> {
	const unreachable = 'The comparison service could not be reached.';
	const response = await fetch(path).catch(() => {
		throw new Error(unreachable);
	});
	if (response.ok) return (await response.json()) as T;
	const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
	throw new Error(typeof body?.detail === 'string' ? body.detail : unreachable);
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

export function loadComparison(request: Request): Promise<Comparison> {
	const query = new URLSearchParams({ old: request.old, new: request.new });
	if (request.oldTimetable) query.set('old_timetable', request.oldTimetable);
	if (request.newTimetable) query.set('new_timetable', request.newTimetable);
	return get(`/api/compare?${query}`);
}

const DAY = 86_400_000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);

export function weekday(date: string): string {
	return new Intl.DateTimeFormat('en', { weekday: 'long', timeZone: 'UTC' }).format(new Date(date));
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

export type SegmentState = 'added' | 'removed' | 'changed' | 'same';

export interface DiffSegment {
	coordinates: [number, number][];
	state: SegmentState;
	names: [string, string];
	/** Changed lines that use it. */
	lines: string[];
}

export interface DiffStop {
	name: string;
	lon: number;
	lat: number;
	state: 'added' | 'removed';
}

export interface Diff {
	segments: DiffSegment[];
	stops: DiffStop[];
	/** What to zoom to: set when one line is picked out. */
	focus: [number, number][] | null;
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
	lines: Set<string>;
}

/**
 * The segments to draw. A segment is added or removed when no line at all used
 * it on the other day, and changed when a listed, changed line runs over it.
 * With a line selected, its own gains and losses are shown instead.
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
			found = { ends, old: false, new: false, lines: new Set() };
			tallies.set(id, found);
		}
		return found;
	};
	for (const line of inMode) {
		const changed = line.status !== 'unchanged' && listed.has(line);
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
				if (changed) t.lines.add(line.line);
			}
		}
	}

	const own = new Map<string, SegmentState>();
	if (selected) {
		const kept = selected.status === 'unchanged' ? 'same' : 'changed';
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
		let state: SegmentState;
		if (selected) state = own.get(id) ?? 'same';
		else if (t.lines.size) state = !t.old ? 'added' : !t.new ? 'removed' : 'changed';
		else state = 'same';
		// A link that is gone, and whose lines are filtered out, is not background either.
		if (!t.new && state === 'same' && !own.has(id)) continue;
		const coordinates: [number, number][] = [
			[a.lon, a.lat],
			[b.lon, b.lat]
		];
		if (own.has(id)) focus.push(...coordinates);
		segments.push({ coordinates, state, names: [a.name, b.name], lines: [...t.lines] });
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
	return { segments, stops, focus: focus.length ? focus : null };
}
