import { expect, it } from 'vitest';

import { DEFAULT_FILTERS, tripsQuery } from './filters';

it('averages Monday to Friday over five days', () => {
	const { sql, params } = tripsQuery(DEFAULT_FILTERS);

	expect(sql).toContain('w.dow IN (1, 2, 3, 4, 5)');
	expect(sql).toContain('SUM(w.trips_per_day) / 5');
	// The whole day: no band to filter on.
	expect(params).toEqual([]);
});

it('passes band and mode as parameters, and leaves "all" unfiltered', () => {
	expect(
		tripsQuery({ mode: "tram' OR 1=1", band: 'night', weekday: 7, date: null }).params
	).toEqual(['night', "tram' OR 1=1"]);
	const { sql, params } = tripsQuery({ mode: 'all', band: 'all', weekday: 6, date: null });
	expect(params).toEqual([]);
	expect(sql).toContain('w.dow IN (6)');
	expect(sql).not.toContain('?');
});
