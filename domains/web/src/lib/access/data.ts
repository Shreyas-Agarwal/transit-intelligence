/**
 * The Access page's data: the files `export_access` wrote, read through the API, and the one
 * live question, which places can be reached from a station.
 */
import { isPublished } from '../data/api';

export type Tau = 30 | 60 | 90;
export const TAUS: readonly Tau[] = [30, 60, 90];

export interface Extreme {
	station_name: string;
	canton: string | null;
	r30: number;
	r60: number;
	r90: number;
}

export interface AccessIndex {
	format: number;
	snapshot: string;
	date: string;
	time: string;
	window_secs: number;
	step_secs: number;
	taus: Tau[];
	resolutions: number[];
	map_resolution: number;
	origins_in_switzerland: number;
	destination_places: number;
	extremes: { most_connected: Extreme[]; least_connected: Extreme[] };
	note: string;
}

/** Columns, one entry per hexagon: R is what a hexagon reaches, A how many places reach it. */
export interface Hexagons {
	cells: number;
	id: string[];
	/** lon, lat, lon, lat, … */
	outline: number[][];
	land: number[];
	canton: (string | null)[];
	stations: number[];
	r30: number[];
	r60: number[];
	r90: number[];
	a30: number[];
	a60: number[];
	a90: number[];
}

export interface Stations {
	count: number;
	/** `station_idx`, which the engine takes. */
	idx: number[];
	name: string[];
	lat: number[];
	lon: number[];
	canton: (string | null)[];
	r30: number[];
	r60: number[];
	r90: number[];
	a30: number[];
	a60: number[];
	a90: number[];
}

export interface Lorenz {
	gini: number;
	lorenz?: [number, number][];
	cantons?: Record<string, { gini: number; lorenz: [number, number][] }>;
}

export interface Inequality {
	definition: string;
	resolutions: Record<
		string,
		{ cells: number; land_cells: number } & Record<'r30' | 'r60' | 'r90', Lorenz>
	>;
}

export interface Share {
	origins: number;
	possible_pairs: number;
	share_30: number;
	share_60: number;
	share_90: number;
}

export interface Network {
	definition: string;
	destination_places: number;
	national: Share;
	cantons: Record<string, Share>;
}

export interface Reached {
	name: string;
	lat: number;
	lon: number;
	minutes: number;
}

export interface Origin {
	station: number;
	depart: string;
	date: string;
	places: Reached[];
	took_ms: number;
}

export interface Access {
	index: AccessIndex;
	hexagons: Hexagons;
	stations: Stations;
	inequality: Inequality;
	network: Network;
}

export const UNAVAILABLE =
	'The Access page reads its data from the API; the published site does not have it yet.';

async function fetchJson<T>(path: string): Promise<T> {
	const response = await fetch(path).catch(() => {
		throw new Error('The service could not be reached.');
	});
	const body: unknown = await response.json().catch(() => undefined);
	if (response.ok && body !== undefined) return body as T;
	const detail = (body as { detail?: unknown } | undefined)?.detail;
	throw new Error(typeof detail === 'string' ? detail : 'The access data could not be loaded.');
}

const file = <T>(name: string) => fetchJson<T>(`/api/access/${name}`);

/** The hexagon file of a resolution, which is lighter than the whole country at the finest. */
export const loadHexagons = (resolution: number) => file<Hexagons>(`hexagons_r${resolution}.json`);

export async function loadAccess(): Promise<Access> {
	if (isPublished()) throw new Error(UNAVAILABLE);
	const index = await file<AccessIndex>('index.json');
	const [hexagons, stations, inequality, network] = await Promise.all([
		loadHexagons(index.map_resolution),
		file<Stations>('stations.json'),
		file<Inequality>('inequality.json'),
		file<Network>('network.json')
	]);
	return { index, hexagons, stations, inequality, network };
}

export const loadOrigin = (station: number) =>
	fetchJson<Origin>(`/api/access/origin?station=${station}`);
