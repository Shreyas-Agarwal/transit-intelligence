/** The queries, run by DuckDB itself over small tables named as the exported files. */
import { createRequire } from 'node:module';
import path from 'node:path';

import { beforeAll, expect, it } from 'vitest';

import { ridesQuery, stationsQuery, walksQuery } from './queries.ts';

type Row = Record<string, unknown>;
let run: (query: { sql: string; params: (string | number)[] }) => Row[];

beforeAll(async () => {
	const require = createRequire(import.meta.url);
	const entry = require.resolve('@duckdb/duckdb-wasm/dist/duckdb-node-blocking.cjs');
	const duckdb = require(entry);
	const bundle = (name: string) => ({
		mainModule: path.join(path.dirname(entry), `duckdb-${name}.wasm`),
		mainWorker: null
	});
	const db = await duckdb.createDuckDB(
		{ mvp: bundle('mvp'), eh: bundle('eh') },
		new duckdb.VoidLogger(),
		duckdb.NODE_RUNTIME
	);
	await db.instantiate(() => {});
	const connection = db.connect();
	connection.query(`
		CREATE TABLE "nodes.parquet" AS SELECT * FROM (VALUES
			(1::BIGINT, 47.0::DOUBLE, 8.0::DOUBLE, true), (2, NULL, NULL, false)
		) AS t(station_key, station_lat, station_lon, inside)`);
	// 1->2 by two modes, 2->3 once a week on Saturdays, 3->4 with no runtime.
	connection.query(`
		CREATE TABLE "edges.parquet" AS SELECT * FROM (VALUES
			(10, 1::BIGINT, 2::BIGINT, 90.0::DOUBLE), (11, 1, 2, 60.0), (20, 2, 3, 120.0), (30, 3, 4, NULL)
		) AS t(edge_key, source_station_key, target_station_key, mean_runtime_s)`);
	connection.query(`
		CREATE TABLE "weights.parquet" AS
			SELECT edge AS edge_key, day::TINYINT AS dow, 'am_peak' AS band, 1.0 AS trips_per_day
			FROM (VALUES (10), (11), (30)) AS e(edge), range(1, 6) AS d(day)
			UNION ALL SELECT 20, 6, 'midday', 0.5`);
	connection.query(`
		CREATE TABLE "walks.parquet" AS SELECT * FROM (VALUES
			(1::BIGINT, 2::BIGINT, 100.0::DOUBLE, 108.0::DOUBLE, false),
			(2, 3, 300.0, 325.0, false),
			(3, 4, 900.0, 240.0, true)
		) AS t(source_station_key, target_station_key, distance_m, walk_s, from_feed)`);
	run = ({ sql, params }) => {
		const statement = connection.prepare(sql);
		const rows = statement
			.query(...params)
			.toArray()
			.map((row: { toJSON(): Row }) => row.toJSON());
		statement.close();
		return rows;
	};
});

const sorted = (rows: Row[]) => rows.sort((a, b) => Number(a.source) - Number(b.source));

it('gives one row per running pair, with the fastest runtime', () => {
	expect(sorted(run(ridesQuery('weekdays', 'am_peak')))).toEqual([
		{ source: 1, target: 2, seconds: 60 },
		{ source: 3, target: 4, seconds: 60 }
	]);
});

it('leaves out a pair below a trip a day, and reads all bands when asked', () => {
	expect(run(ridesQuery('saturday', 'all'))).toEqual([]);
	expect(run(ridesQuery('weekdays', 'all'))).toHaveLength(2);
	expect(run(ridesQuery('weekdays', 'night'))).toEqual([]);
});

it('takes the listed transfers and the walks within the limit', () => {
	const targets = (limit: number) =>
		sorted(run(walksQuery(limit))).map((row) => [row.source, row.target]);

	expect(targets(0)).toEqual([[3, 4]]);
	expect(targets(250)).toEqual([
		[1, 2],
		[3, 4]
	]);
	expect(targets(400)).toHaveLength(3);
});

it('leaves out a station with no position', () => {
	expect(run(stationsQuery())).toEqual([{ key: 1, lat: 47, lon: 8, inside: true }]);
});
