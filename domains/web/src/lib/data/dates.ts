/** Dates are shown as dd/mm/yyyy everywhere; data keeps yyyy-mm-dd. */

/** Takes `yyyy-mm-dd`, or a snapshot name ending in `yyyymmdd`. */
export function formatDate(date: string): string {
	return date.replace(/^(?:.*_)?(\d{4})-?(\d{2})-?(\d{2})$/, '$3/$2/$1');
}

/** `dd/mm/yyyy` (or with `.` or `-`) to `yyyy-mm-dd`; `null` if it is no date. */
export function parseDate(text: string): string | null {
	const match = /^\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s*$/.exec(text);
	if (!match) return null;
	const [, day, month, year] = match;
	const iso = `${year}-${month!.padStart(2, '0')}-${day!.padStart(2, '0')}`;
	const time = Date.parse(iso);
	// Rejects 31/02, which would otherwise roll over into March.
	return !Number.isNaN(time) && new Date(time).toISOString().startsWith(iso) ? iso : null;
}
