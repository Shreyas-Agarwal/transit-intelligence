/**
 * The table work of the analysis, done by DuckDB (ADR 0012): which station
 * pairs run in a day type and band, and which walks count. The graph work on
 * the result is in `graph.ts` and `closure.ts`.
 */
import type { Band } from '../data/filters.ts';

export type Day = 'weekdays' | 'saturday' | 'sunday';

const WEEKDAY_NUMBERS: Record<Day, number[]> = {
	weekdays: [1, 2, 3, 4, 5],
	saturday: [6],
	sunday: [7]
};

/** As in `resilience.py`: a pair runs when it averages this many trips a day. */
const MIN_TRIPS_PER_DAY = 1;
/** For a link the timetable gives no runtime. */
const UNKNOWN_RUNTIME_S = 60;

interface Query {
	sql: string;
	params: (string | number)[];
}

export function stationsQuery(): Query {
	return {
		sql: `
			SELECT CAST(station_key AS DOUBLE) AS key, station_lat AS lat, station_lon AS lon, inside
			FROM 'nodes.parquet'
			WHERE station_lat IS NOT NULL AND station_lon IS NOT NULL`,
		params: []
	};
}

/** One row per direction of each running pair, with its fastest mode's runtime. */
export function ridesQuery(day: Day, band: Band): Query {
	const days = WEEKDAY_NUMBERS[day];
	const where = [`dow IN (${days.join(', ')})`];
	const params: string[] = [];
	if (band !== 'all') {
		where.push('band = ?');
		params.push(band);
	}
	const sql = `
		WITH running AS (
			SELECT edge_key, SUM(trips_per_day) / ${days.length} AS trips
			FROM 'weights.parquet'
			WHERE ${where.join(' AND ')}
			GROUP BY edge_key
		)
		SELECT CAST(e.source_station_key AS DOUBLE) AS source,
		       CAST(e.target_station_key AS DOUBLE) AS target,
		       COALESCE(MIN(e.mean_runtime_s), ${UNKNOWN_RUNTIME_S}) AS seconds
		FROM running
		JOIN 'edges.parquet' AS e USING (edge_key)
		GROUP BY e.source_station_key, e.target_station_key
		HAVING SUM(running.trips) >= ${MIN_TRIPS_PER_DAY}`;
	return { sql, params };
}

/** The feed's transfers, and straight-line walks up to `limit` metres. */
export function walksQuery(limit: number): Query {
	return {
		sql: `
			SELECT CAST(source_station_key AS DOUBLE) AS source,
			       CAST(target_station_key AS DOUBLE) AS target, walk_s AS seconds
			FROM 'walks.parquet'
			WHERE from_feed OR (CAST(? AS DOUBLE) > 0 AND distance_m <= CAST(? AS DOUBLE))`,
		params: [limit, limit]
	};
}
