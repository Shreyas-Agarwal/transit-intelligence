/**
 * The one place the site loads data (ADR 0013). Today it is the exported
 * Parquet read by DuckDB in the browser (ADR 0012); a live source is added
 * here, without changing the pages.
 */
import ehWorker from '@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js?url';
import ehWasm from '@duckdb/duckdb-wasm/dist/duckdb-eh.wasm?url';

import type { Ride, Station as Located, Walk } from '../analysis/graph';
import type { Assumptions, Calls } from '../delays/cascade';
import type { Trips } from '../delays/departures';
import type { Profiles } from '../delays/profiles';
import {
	centralityQuery,
	contextsQuery,
	cutsQuery,
	ridesQuery,
	stationsQuery,
	walksQuery,
	type Day
} from '../analysis/queries';
import type { ContextRow, CutRow } from '../analysis/view';
import { dataBase } from './cities';
import { bandRates, bandTotalsQuery, tripsQuery, type Band, type Filters } from './filters';

export interface Station {
	key: number;
	name: string;
	lon: number;
	lat: number;
}

export interface Edge {
	key: number;
	mode: string;
	source: number;
	target: number;
	coordinates: [number, number][];
}

export interface Meta {
	snapshot: string;
	contract_version: string;
	region: { min_lat: number; max_lat: number; min_lon: number; max_lon: number };
}

export interface Network {
	meta: Meta;
	stations: Station[];
	edges: Edge[];
	modes: string[];
	/** Trips per day by edge key; edges with none are absent. */
	trips(filters: Filters): Promise<Map<number, number>>;
	/** Trips per hour in each time band, under the mode and weekday filters. */
	bandRates(filters: Filters): Promise<Record<Band, number>>;
	/** Loads the analysis page's files the first time it is asked. */
	analysis(): Promise<AnalysisData>;
	/** Loads the delay page's files the first time it is asked. */
	delays(): Promise<DelayData>;
	close(): Promise<void>;
}

export interface AnalysisData {
	stations: Located[];
	betweenness: Map<number, number>;
	contexts: ContextRow[];
	cuts: CutRow[];
	/** The directed pairs that run in a day type and band. */
	rides(day: Day, band: Band): Promise<Ride[]>;
	walks(limitM: number): Promise<Walk[]>;
}

export interface Place {
	name: string;
	lon: number;
	lat: number;
	inside: boolean;
}

/** One service day's calls, and the delay profiles worked out from them. */
export interface DelayData {
	date: string;
	assumptions: Assumptions;
	profiles: Profiles;
	calls: Calls;
	/** The station of each call, indexing `stations`. */
	station: Int32Array;
	/** Per trip, the trip the same vehicle runs next, or -1. */
	nextTrip: Int32Array;
	trips: Trips;
	stations: Place[];
}

const CONTRACT_VERSION = '4';
const FILES = ['nodes.parquet', 'edges.parquet', 'weights.parquet'];
const ANALYSIS_FILES = ['walks.parquet', 'contexts.parquet', 'cuts.parquet'];
const DELAY_FILES = ['delay_calls.parquet', 'delay_trips.parquet', 'delay_stations.parquet'];

async function download(base: string, file: string): Promise<Response> {
	const response = await fetch(`${base}/${file}`);
	if (!response.ok) throw new Error(`Could not load ${file} (HTTP ${response.status})`);
	return response;
}

/** The network of one city, as `export_web` wrote it. */
export async function loadNetwork(city: string): Promise<Network> {
	const base = dataBase(city);
	// Loaded here, not at the top: its Node build fails when the pages are prerendered.
	const duckdb = await import('@duckdb/duckdb-wasm');
	const meta = (await (await download(base, 'meta.json')).json()) as Meta;
	if (meta.contract_version !== CONTRACT_VERSION) {
		throw new Error(
			`The data has contract version ${meta.contract_version}; this site reads ${CONTRACT_VERSION}`
		);
	}

	const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(ehWorker));
	await db.instantiate(ehWasm);
	const register = (files: string[]) =>
		Promise.all(
			files.map(async (file) => {
				const bytes = new Uint8Array(await (await download(base, file)).arrayBuffer());
				await db.registerFileBuffer(file, bytes);
			})
		);
	await register(FILES);
	const connection = await db.connect();

	const rows = async (sql: string, params: (string | number)[] = []) => {
		const statement = await connection.prepare(sql);
		try {
			return (await statement.query(...params)).toArray();
		} finally {
			await statement.close();
		}
	};

	const stations: Station[] = (
		await rows(`
			SELECT CAST(station_key AS DOUBLE) AS key, station_name AS name,
			       station_lon AS lon, station_lat AS lat
			FROM 'nodes.parquet'
			WHERE station_lon IS NOT NULL AND station_lat IS NOT NULL`)
	).map((r) => ({ key: r.key, name: r.name ?? 'Unnamed station', lon: r.lon, lat: r.lat }));

	const edges: Edge[] = (
		await rows(`
			SELECT CAST(edge_key AS DOUBLE) AS key, mode,
			       CAST(source_station_key AS DOUBLE) AS source,
			       CAST(target_station_key AS DOUBLE) AS target,
			       to_json(coordinates)::VARCHAR AS coordinates
			FROM 'edges.parquet'
			WHERE coordinates IS NOT NULL`)
	).map((r) => ({
		key: r.key,
		mode: r.mode,
		source: r.source,
		target: r.target,
		coordinates: JSON.parse(r.coordinates)
	}));

	const run = async <T>({ sql, params }: { sql: string; params: (string | number)[] }) =>
		(await rows(sql, params)).map((r) => r.toJSON() as T);

	const loadAnalysis = async (): Promise<AnalysisData> => {
		await register(ANALYSIS_FILES);
		const centrality = await run<{ key: number; betweenness: number }>(centralityQuery());
		const cuts = await run<Omit<CutRow, 'cut'> & { cut: string }>(cutsQuery());
		return {
			stations: await run<Located>(stationsQuery()),
			betweenness: new Map(centrality.map((r) => [r.key, r.betweenness ?? 0])),
			contexts: await run<ContextRow>(contextsQuery()),
			cuts: cuts.map((r) => ({ ...r, cut: JSON.parse(r.cut) as number[] })),
			rides: (day, band) => run<Ride>(ridesQuery(day, band)),
			walks: (limitM) => run<Walk>(walksQuery(limitM))
		};
	};
	let analysis: Promise<AnalysisData> | undefined;

	const loadDelays = async (): Promise<DelayData> => {
		const described = (await (await download(base, 'delay.json')).json()) as Pick<
			DelayData,
			'date' | 'assumptions' | 'profiles'
		>;
		await register(DELAY_FILES);
		const table = await connection.query(`FROM 'delay_calls.parquet'`);
		const column = (name: string) => Int32Array.from(table.getChild(name)!.toArray() as Int32Array);
		const trips = await run<{ line: string; mode: string; headsign: string; next_trip: number }>({
			sql: `FROM 'delay_trips.parquet'`,
			params: []
		});
		return {
			...described,
			calls: {
				trip: column('trip'),
				platform: column('platform'),
				lane: column('lane'),
				arrival: column('arrival'),
				departure: column('departure')
			},
			station: column('station'),
			nextTrip: Int32Array.from(trips, (t) => t.next_trip),
			trips: {
				line: trips.map((t) => t.line),
				mode: trips.map((t) => t.mode),
				headsign: trips.map((t) => t.headsign ?? '')
			},
			stations: await run<Place>({ sql: `FROM 'delay_stations.parquet'`, params: [] })
		};
	};
	let delays: Promise<DelayData> | undefined;

	return {
		meta,
		stations,
		edges,
		modes: [...new Set(edges.map((e) => e.mode))].sort(),
		async trips(filters) {
			const { sql, params } = tripsQuery(filters);
			return new Map((await rows(sql, params)).map((r) => [r.edge_key, r.trips]));
		},
		async bandRates(filters) {
			const { sql, params } = bandTotalsQuery(filters);
			return bandRates(Object.fromEntries((await rows(sql, params)).map((r) => [r.band, r.trips])));
		},
		analysis: () => (analysis ??= loadAnalysis()),
		delays: () => (delays ??= loadDelays()),
		async close() {
			await connection.close();
			await db.terminate();
		}
	};
}
