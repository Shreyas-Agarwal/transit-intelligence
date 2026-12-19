/**
 * Where Compare and Run get their data: the API (domains/api) under `/api`, or,
 * in a `PUBLIC_DATA_MODE=static` build, the files exported from it (ADR 0020).
 * The callers ask for API paths either way.
 */
import type { TimetableInfo } from './comparison';

const BASE = '/data/published';
const FORMAT = 2;

export interface PublishedPair {
	old: string;
	new: string;
	old_timetable?: string;
	new_timetable?: string;
	label?: string;
	file: string;
}

/** What one city offers in the published data. */
export interface PublishedCity {
	id: string;
	dates: string[];
	labels: Record<string, string>;
	pairs: PublishedPair[];
}

export interface PublishedIndex {
	format: number;
	cities: PublishedCity[];
	timetables: TimetableInfo[];
	hash: string;
}

export const isPublished = (): boolean => import.meta.env.PUBLIC_DATA_MODE === 'static';

export function get<T>(path: string): Promise<T> {
	return isPublished() ? fromFiles<T>(path) : request<T>(path, 'The service could not be reached.');
}

async function request<T>(url: string, failure: string): Promise<T> {
	const response = await fetch(url).catch(() => {
		throw new Error(failure);
	});
	const body: unknown = await response.json().catch(() => undefined);
	if (response.ok && body !== undefined) return body as T;
	const detail = (body as { detail?: unknown } | undefined)?.detail;
	throw new Error(typeof detail === 'string' ? detail : failure);
}

const UNREADABLE = 'The published data could not be loaded.';
let index: Promise<PublishedIndex> | undefined;

/** What the public site offers for a city; `null` when the API answers instead. */
export async function published(city: string): Promise<PublishedCity | null> {
	if (!isPublished()) return null;
	const found = (await loadIndex()).cities.find((c) => c.id === city);
	if (!found) throw new Error('That city is not in the published data.');
	return found;
}

function loadIndex(): Promise<PublishedIndex> {
	index ??= request<PublishedIndex>(`${BASE}/index.json`, UNREADABLE)
		.then((found) => {
			if (found.format !== FORMAT) throw new Error(UNREADABLE);
			return found;
		})
		.catch((error: unknown) => {
			// Not remembered, so that the next view tries again.
			index = undefined;
			throw error;
		});
	return index;
}

const SIDES = ['old', 'new', 'old_timetable', 'new_timetable'] as const;

async function fromFiles<T>(path: string): Promise<T> {
	const { pathname, searchParams } = new URL(path, 'http://site');
	const { cities, timetables, hash } = await loadIndex();
	if (pathname === '/api/timetables') return timetables as T;

	const offered = cities.find((c) => c.id === searchParams.get('city'));
	let file: string | undefined;
	if (pathname === '/api/vehicles') {
		const date = searchParams.get('date');
		if (offered && date && offered.dates.includes(date)) file = `${offered.id}/run/${date}.json`;
	} else if (pathname === '/api/compare') {
		file = offered?.pairs.find((pair) =>
			SIDES.every((side) => (pair[side] ?? null) === searchParams.get(side))
		)?.file;
	}
	if (!file) throw new Error('That is not in the published data.');
	// The hash changes with the data, so the files can be cached for good.
	return request<T>(`${BASE}/${file}?v=${hash}`, UNREADABLE);
}
