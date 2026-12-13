/** What the analysis page says about the figures: picking, ranking and wording. */
import type { Band } from '../data/filters.ts';
import type { Day } from './queries.ts';

export interface Context {
	day: Day;
	band: Band;
	walk: number;
}

export interface ContextRow {
	day: Day;
	band: Band;
	walk_m: number;
	stations: number;
	links: number;
	station_cuts: number;
	link_cuts: number;
	departures: number;
	departures_behind: number;
}

export interface CutRow {
	day: Day;
	band: Band;
	walk_m: number;
	kind: 'station' | 'link';
	station: number;
	/** The far end of a link; `null` for a station. */
	other: number | null;
	departures: number;
	cut: number[];
}

const same = (row: { day: Day; band: Band; walk_m: number }, { day, band, walk }: Context) =>
	row.day === day && row.band === band && row.walk_m === walk;

export const contextOf = (rows: ContextRow[], context: Context) =>
	rows.find((row) => same(row, context));

/** Worst first, as the rows arrive. */
export const cutsOf = (rows: CutRow[], context: Context, kind: CutRow['kind']) =>
	rows.filter((row) => row.kind === kind && same(row, context));

/** 1 for the most central station. */
export function ranks(betweenness: Map<number, number>): Map<number, number> {
	const order = [...betweenness].sort((a, b) => b[1] - a[1] || a[0] - b[0]);
	return new Map(order.map(([key], i) => [key, i + 1]));
}

export const percent = (share: number) => `${(share * 100).toFixed(1)}%`;

export const minutes = (seconds: number, digits = 1) => (seconds / 60).toFixed(digits);

/** Names the part of a cut-off group that the data may not show the whole of. */
export function cutNote(cut: number[], inside: ReadonlySet<number>): string {
	const beyond = cut.filter((key) => !inside.has(key)).length;
	return beyond ? `${beyond} beyond the Zurich box: may have other routes` : '';
}
