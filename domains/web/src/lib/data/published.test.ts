import { describe, expect, it } from 'vitest';

import { dateLabel, defaultDate, pairLabel } from './published';

describe('the pickers', () => {
	it('name a date by weekday, day and label', () => {
		expect(dateLabel('2026-12-13', { '2026-12-13': 'New' })).toBe('Sun 13/12/2026 · New');
		expect(dateLabel('2026-12-09', {})).toBe('Wed 09/12/2026');
	});

	it('name a pair by its days, or by its publications when the day is the same', () => {
		const file = 'x';
		expect(pairLabel({ old: '2026-12-09', new: '2026-12-16', file })).toBe(
			'Wed 09/12/2026 → Wed 16/12/2026'
		);
		const same = { old: '2026-12-09', new: '2026-12-09', file };
		expect(
			pairLabel({ ...same, old_timetable: 'gtfs_20260805', new_timetable: 'gtfs_20260808' })
		).toBe('Wed 09/12/2026, as published 05/08/2026 → 08/08/2026');
	});

	it('open on the latest date that has been reached', () => {
		const dates = ['2026-08-05', '2026-12-09', '2026-12-16'];
		expect(defaultDate(dates, '2026-12-13')).toBe('2026-12-09');
		expect(defaultDate(dates, '2026-01-01')).toBe('2026-08-05');
		expect(defaultDate([], '2026-01-01')).toBeUndefined();
	});
});
