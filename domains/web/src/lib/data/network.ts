/**
 * The one place the site loads data (ADR 0013). Today it is the exported
 * Parquet read by DuckDB in the browser (ADR 0012); a live source is added
 * here, without changing the pages.
 */
import * as duckdb from '@duckdb/duckdb-wasm';
import ehWorker from '@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js?url';
import ehWasm from '@duckdb/duckdb-wasm/dist/duckdb-eh.wasm?url';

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
	close(): Promise<void>;
}

const CONTRACT_VERSION = '3';
const FILES = ['nodes.parquet', 'edges.parquet', 'weights.parquet'];

async function download(base: string, file: string): Promise<Response> {
	const response = await fetch(`${base}/${file}`);
	if (!response.ok) throw new Error(`Could not load ${file} (HTTP ${response.status})`);
	return response;
}

export async function loadNetwork(base = '/data'): Promise<Network> {
	const meta = (await (await download(base, 'meta.json')).json()) as Meta;
	if (meta.contract_version !== CONTRACT_VERSION) {
		throw new Error(
			`The data has contract version ${meta.contract_version}; this site reads ${CONTRACT_VERSION}`
		);
	}

	const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(ehWorker));
	await db.instantiate(ehWasm);
	await Promise.all(
		FILES.map(async (file) => {
			const bytes = new Uint8Array(await (await download(base, file)).arrayBuffer());
			await db.registerFileBuffer(file, bytes);
		})
	);
	const connection = await db.connect();

	const rows = async (sql: string, params: string[] = []) => {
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
		async close() {
			await connection.close();
			await db.terminate();
		}
	};
}
