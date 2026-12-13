import { expect, it } from 'vitest';

import { bandRates, bandTotalsQuery, DEFAULT_FILTERS, tripsQuery } from './filters';

it('averages Monday to Friday over five days', () => {
	const { sql, params } = tripsQuery(DEFAULT_FILTERS);

	expect(sql).toContain('w.dow IN (1, 2, 3, 4, 5)');
	expect(sql).toContain('SUM(w.trips_per_day) / 5');
	expect(params).toEqual(['am_peak']);
});

it('passes band and mode as parameters, and leaves "all" unfiltered', () => {
	expect(tripsQuery({ mode: "tram' OR 1=1", band: 'night', weekday: 7 }).params).toEqual([
		'night',
		"tram' OR 1=1"
	]);
	const { sql, params } = tripsQuery({ mode: 'all', band: 'all', weekday: 6 });
	expect(params).toEqual([]);
	expect(sql).toContain('w.dow IN (6)');
	expect(sql).not.toContain('?');
});

it('totals each band under the mode and weekday, whatever band is picked', () => {
	const { sql, params } = bandTotalsQuery({ mode: 'tram', band: 'night', weekday: 6 });

	expect(sql).toContain('GROUP BY w.band');
	expect(params).toEqual(['tram']);
});

it('gives trips per hour for each band and the whole day', () => {
	expect(bandRates({ night: 60, am_peak: 90 })).toMatchObject({
		all: 6.25,
		night: 10,
		am_peak: 30,
		midday: 0
	});
});
