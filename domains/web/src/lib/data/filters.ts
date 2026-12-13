/** What the map is showing, and the query that produces it. */

export const BANDS = ['night', 'am_peak', 'midday', 'pm_peak', 'evening'] as const;
export type Band = (typeof BANDS)[number] | 'all';

export const BAND_LABELS: Record<Band, string> = {
	all: 'All day',
	night: 'Night 00–06',
	am_peak: 'AM peak 06–09',
	midday: 'Midday 09–16',
	pm_peak: 'PM peak 16–19',
	evening: 'Evening 19–24'
};

export const BAND_HOURS: Record<Band, number> = {
	all: 24,
	night: 6,
	am_peak: 3,
	midday: 7,
	pm_peak: 3,
	evening: 5
};

/** The band picker's two rows: its name and its hours. */
export const BAND_CHOICES: { value: Band; name: string; hours: string }[] = [
	{ value: 'all', name: 'All day', hours: '00–24' },
	{ value: 'night', name: 'Night', hours: '00–06' },
	{ value: 'am_peak', name: 'AM peak', hours: '06–09' },
	{ value: 'midday', name: 'Midday', hours: '09–16' },
	{ value: 'pm_peak', name: 'PM peak', hours: '16–19' },
	{ value: 'evening', name: 'Evening', hours: '19–24' }
];

/** ISO weekday (1 = Monday), or the average of Monday to Friday. */
export type Weekday = 'weekdays' | 1 | 2 | 3 | 4 | 5 | 6 | 7;

export const WEEKDAYS: { value: Weekday; label: string }[] = [
	{ value: 'weekdays', label: 'Mon–Fri' },
	{ value: 1, label: 'Monday' },
	{ value: 2, label: 'Tuesday' },
	{ value: 3, label: 'Wednesday' },
	{ value: 4, label: 'Thursday' },
	{ value: 5, label: 'Friday' },
	{ value: 6, label: 'Saturday' },
	{ value: 7, label: 'Sunday' }
];

export interface Filters {
	/** A mode family, or `all`. */
	mode: string;
	band: Band;
	weekday: Weekday;
}

export const DEFAULT_FILTERS: Filters = { mode: 'all', band: 'am_peak', weekday: 'weekdays' };

/**
 * Trips per day on each edge under the filters. A weekday with no row for an
 * edge had no trips, so the Mon–Fri average divides by five, not by the rows.
 */
export function tripsQuery({ mode, band, weekday }: Filters): { sql: string; params: string[] } {
	const days = weekday === 'weekdays' ? [1, 2, 3, 4, 5] : [weekday];
	const where = [`w.dow IN (${days.map(Number).join(', ')})`];
	const params: string[] = [];
	if (band !== 'all') {
		where.push('w.band = ?');
		params.push(band);
	}
	if (mode !== 'all') {
		where.push('e.mode = ?');
		params.push(mode);
	}
	const sql = `
		SELECT CAST(w.edge_key AS DOUBLE) AS edge_key,
		       SUM(w.trips_per_day) / ${days.length} AS trips
		FROM 'weights.parquet' AS w
		JOIN 'edges.parquet' AS e USING (edge_key)
		WHERE ${where.join(' AND ')}
		GROUP BY w.edge_key`;
	return { sql, params };
}

/** Trips per day on all links in each band, for the heights in the band picker. */
export function bandTotalsQuery({ mode, weekday }: Filters): { sql: string; params: string[] } {
	const days = weekday === 'weekdays' ? [1, 2, 3, 4, 5] : [weekday];
	const where = [`w.dow IN (${days.map(Number).join(', ')})`];
	const params: string[] = [];
	if (mode !== 'all') {
		where.push('e.mode = ?');
		params.push(mode);
	}
	const sql = `
		SELECT w.band AS band, SUM(w.trips_per_day) / ${days.length} AS trips
		FROM 'weights.parquet' AS w
		JOIN 'edges.parquet' AS e USING (edge_key)
		WHERE ${where.join(' AND ')}
		GROUP BY w.band`;
	return { sql, params };
}

/** Trips per hour in each band and over the whole day. */
export function bandRates(totals: Partial<Record<Band, number>>): Record<Band, number> {
	const day = BANDS.reduce((sum, band) => sum + (totals[band] ?? 0), 0);
	const rate = (band: Band) => (band === 'all' ? day : (totals[band] ?? 0)) / BAND_HOURS[band];
	return Object.fromEntries(BAND_CHOICES.map((c) => [c.value, rate(c.value)])) as Record<
		Band,
		number
	>;
}
