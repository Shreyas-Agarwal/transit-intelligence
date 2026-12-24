/**
 * The Access page's data: the files `export_access` wrote, read through the API, and the one
 * live question, which places can be reached from a station.
 */
import type { FeatureCollection, MultiPolygon, Polygon } from 'geojson';
import { isPublished } from '../data/api';

export type Tau = 30 | 60 | 90;
export const TAUS: readonly Tau[] = [30, 60, 90];

export type Day = 'weekday' | 'saturday' | 'sunday';
export const DAYS: readonly Day[] = ['weekday', 'saturday', 'sunday'];

/** The grid of days and times the temporal dataset covers. */
export interface Grid {
	/** Day type to its date, yyyy-mm-dd. */
	days: Record<Day, string>;
	/** HH:MM, in order. */
	times: string[];
	/** Fewer places than this within 60 minutes is "almost nothing". */
	floor: number;
}

/** What can be taken out of the network; cable cars go with the funiculars. */
export type Removal = 'bus' | 'rail' | 'tram' | 'ferry' | 'cable';
export const REMOVALS: readonly Removal[] = ['bus', 'rail', 'tram', 'ferry', 'cable'];

/** Names the values of a day and time, as the files and figures do. */
export const cellKey = (day: Day, time: string) => `${day}_${time.replace(':', '')}`;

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
	grid: Grid | null;
	/** The modes that can be taken out, at the baseline only; null when that was not computed. */
	without: Record<Removal, number> | null;
	/** The corridors that can be closed and the services that can be cut, at the baseline only. */
	closed: Closure[] | null;
}

export interface Closure {
	slug: string;
	kind: 'corridor' | 'service' | 'interchange';
	name: string;
}

/** What differs between the cells of the grid: the values of every hexagon, in file order. */
export type Values = Record<'r30' | 'r60' | 'r90' | 'a30' | 'a60' | 'a90', number[]>;

/** The figures of one day and time, in the order of 30, 60 and 90 minutes. */
export interface Figures {
	/** Pairs within reach, as a share: 'CH' and each canton. */
	share: Record<string, [number, number, number]>;
	/** By hexagon resolution. */
	gini: Record<string, [number, number, number]>;
	lorenz: [number, number][][];
}

export interface CantonTime {
	canton: string;
	day: Day;
	time: string;
	stations: number;
	median_r60: number;
	share_under_floor: number;
}

export interface Temporal {
	cantons: CantonTime[];
	summary: Record<string, unknown>;
}

/** What `modes.json` says of one removal, and of the journeys with every mode. */
export interface ModeSummary {
	journeys: number;
	uses: Record<string, number>;
	multimodal: number;
	bus_then_rail: number;
	without: Record<
		Removal,
		{ pairs_lost: number; pairs_lost_to_kept: number; stations_cut_off: number }
	>;
	interchanges: { place_name: string; canton: string; share: number; main_pair: string }[];
}

export interface ModeData {
	without: Record<
		Removal,
		{ figures: Figures; cantons: Pick<CantonTime, 'canton' | 'median_r60' | 'share_under_floor'>[] }
	>;
	summary: ModeSummary;
}

/** R(60) per station, in the order of `idx`: with every mode, and without each one. */
export type ModeStations = { idx: number[] } & Record<'all' | Removal, number[]>;

export interface LinkGain {
	a: string;
	b: string;
	mode: string;
	before: number;
	after: number;
	gain: number;
}

/** What a scenario does to the journeys within 90 minutes; shares are of all of them. */
export interface ClosureFindings extends Closure {
	cancelled_trips: number;
	lost: number;
	diverted: number;
	later: number;
	/** The share of all R(60) that is gone. */
	r60_lost: number;
	/** Minutes added to the diverted journeys that are later at all. */
	extra_minutes: { later: { p50: number | null; p90: number | null } };
	stations_losing_half: number;
	links_most: LinkGain[];
	changes_most: { station: string; gain: number }[];
	/** Of an interchange, its place among the stations by changes made and by betweenness. */
	rank_changes?: number;
}

export interface ClosureData {
	closed: Record<
		string,
		{ figures: Figures; cantons: Pick<CantonTime, 'canton' | 'median_r60' | 'share_under_floor'>[] }
	>;
	summary: {
		scenarios: ClosureFindings[];
		alternatives: { stations: number; losing_over_half: number; only_link: number };
	};
}

/** R(60) per station, in the order of `idx`: `all` undisturbed, and by closure. */
export type ClosureStations = { idx: number[]; all: number[] } & Record<string, number[]>;

/** Per station, in the order of `idx`; `null` where the ratio has nothing to start from. */
export type TemporalStations = { idx: number[] } & Record<string, (number | null)[]>;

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
	day: Day;
	depart: string;
	date: string;
	without: Removal | null;
	closed: string | null;
	places: Reached[];
	took_ms: number;
}

export interface Access {
	index: AccessIndex;
	hexagons: Hexagons;
	stations: Stations;
	inequality: Inequality;
	network: Network;
	figures: Record<string, Figures>;
	temporal: Temporal | null;
	modes: ModeData | null;
	closures: ClosureData | null;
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
	const [hexagons, stations, inequality, network, figures, temporal, modes, closures] =
		await Promise.all([
			loadHexagons(index.map_resolution),
			file<Stations>('stations.json'),
			file<Inequality>('inequality.json'),
			file<Network>('network.json'),
			index.grid ? file<Record<string, Figures>>('figures.json') : Promise.resolve({}),
			index.grid ? file<Temporal>('temporal.json') : Promise.resolve(null),
			index.without ? file<ModeData>('modes.json') : Promise.resolve(null),
			index.closed ? file<ClosureData>('closures.json') : Promise.resolve(null)
		]);
	return { index, hexagons, stations, inequality, network, figures, temporal, modes, closures };
}

/** `cell` is a `cellKey`, `no_<mode>` or `closed_<name>`. */
export const loadCells = (resolution: number, cell: string) =>
	file<Values>(`cells_r${resolution}_${cell}.json`);

export const loadModeStations = () => file<ModeStations>('modes_stations.json');

export const loadClosureStations = () => file<ClosureStations>('closures_stations.json');

export const loadTemporalStations = () => file<TemporalStations>('temporal_stations.json');

export const loadOrigin = (
	station: number,
	day: Day,
	time: string,
	without: Removal | null,
	closed: string | null
) =>
	fetchJson<Origin>(
		`/api/access/origin?station=${station}&day=${day}&time=${time}` +
			(without ? `&without=${without}` : '') +
			(closed ? `&closed=${closed}` : '')
	);

/** One municipality's figures, as `municipalities.json` carries them in its features. */
export interface Municipality {
	bfs: number;
	name: string;
	canton: string;
	/** Departures on the weekday sample, all stations in the municipality. */
	dep_weekday: number;
	/** Departures per hour 06–22 at its busiest station, by day type. */
	dph_weekday: number;
	dph_saturday: number;
	dph_sunday: number;
	/** Places reached within 30, 60 and 90 minutes from its best-reaching station, 12:00. */
	r30: number;
	r60: number;
	r90: number;
	/** How many modes have a departure on the weekday. */
	modes: number;
	bus_only: boolean;
	/** On how many of the three day types a train departs. */
	rail_days: number;
	rail_partial: boolean;
	share_bus: number | null;
	share_rail: number | null;
	hours_weekday: number;
	hubs_reached: number;
	hub_changes: number | null;
	hub_minutes: number | null;
	border_km: number;
	index: number;
	decile: boolean;
	[component: `c_${string}`]: number;
}

export type MunicipalityLayer = FeatureCollection<Polygon | MultiPolygon, Municipality>;

export interface LowRow {
	bfs: number;
	name: string;
	canton: string;
	dph_weekday: number;
	dep_weekday: number;
	r60: number;
	modes: number;
	index: number;
}

export interface Contrast {
	decile: number;
	all: number;
}

export interface Frequency {
	municipalities_with_a_station: number;
	municipalities_with_weekday_service: number;
	hubs: { place_idx: number; name: string; departures: number }[];
	lowest_frequency: LowRow[];
	bus_only: {
		municipalities: number;
		by_canton: { canton: string; bus_only: number; municipalities: number }[];
	};
	rail_on_some_days_only: {
		municipalities: number;
		list: { bfs: number; name: string; canton: string; rail_days: number }[];
	};
	bottom_decile: {
		municipalities: number;
		of: number;
		r60_threshold: number;
		bus_only_share: Contrast;
		no_hub_within_4h_share: Contrast;
		median_departures_per_hour: Contrast;
		within_5_km_of_border_share: Contrast;
		median_border_km: Contrast;
		by_canton: { canton: string; len: number; all: number; share_of_canton: number }[];
	};
	lowest_index: LowRow[];
	highest_index: LowRow[];
	weights: { components: string[]; weight_each: number; note: string };
}

export const loadMunicipalities = () => {
	if (isPublished()) return Promise.reject(new Error(UNAVAILABLE));
	return file<MunicipalityLayer>('municipalities.json');
};
export const loadFrequency = () => file<Frequency>('frequency.json');
