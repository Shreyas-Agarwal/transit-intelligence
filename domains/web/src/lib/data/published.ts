/** How the published dates and pairs read in the pickers. */
import type { PublishedPair } from './api';
import { formatDate } from './dates';

const weekday = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' });
const day = (date: string) => `${weekday.format(new Date(date))} ${formatDate(date)}`;
const noted = (text: string, label?: string) => (label ? `${text} · ${label}` : text);

export function dateLabel(date: string, labels: Record<string, string>): string {
	return noted(day(date), labels[date]);
}

export function pairLabel(pair: PublishedPair): string {
	const { old_timetable: before, new_timetable: after } = pair;
	const published = (version?: string) => (version ? formatDate(version) : 'newest');
	// One day twice: what differs is the publication it is read from.
	if (pair.old === pair.new && (before || after)) {
		const text = `${day(pair.old)}, as published ${published(before)} → ${published(after)}`;
		return noted(text, pair.label);
	}
	return noted(`${day(pair.old)} → ${day(pair.new)}`, pair.label);
}

/** The latest published date up to today, or else the first one there is. */
export function defaultDate(dates: string[], today: string): string | undefined {
	return dates.filter((date) => date <= today).at(-1) ?? dates[0];
}
