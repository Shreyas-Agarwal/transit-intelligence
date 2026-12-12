import { describe, expect, it } from 'vitest';

import { formatDate, parseDate } from './dates';

describe('dates', () => {
	it('are written day first', () => {
		expect(formatDate('2026-12-09')).toBe('09/12/2026');
		expect(formatDate('gtfs_fp2026_20261210')).toBe('10/12/2026');
	});

	it('are read day first', () => {
		expect(parseDate('9/12/2026')).toBe('2026-12-09');
		expect(parseDate('09.12.2026')).toBe('2026-12-09');
	});

	it('that do not exist are refused', () => {
		expect(parseDate('31/02/2026')).toBeNull();
		expect(parseDate('12/16/2026')).toBeNull();
		expect(parseDate('2026-12-09')).toBeNull();
	});
});
