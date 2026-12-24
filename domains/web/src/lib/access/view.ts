/** What the Access page works out from its files: bins, labels, the table of cantons, picking. */
import type { ClosureStations, Municipality, Network, Share, Stations, Tau } from './data';

/** The seven bins of a heatmap: none, then six steps up. */
export const BINS = 7;

/** Rounded to two significant figures, so an edge reads as a number a person would say. */
export function nice(x: number): number {
	if (x < 10) return Math.max(1, Math.round(x));
	const size = 10 ** (Math.floor(Math.log10(x)) - 1);
	return Math.round(x / size) * size;
}

/**
 * The lower edges of the bins above "none": `BINS - 1` of them, strictly increasing, from the
 * quantiles of the positive values. Fewer when the values do not have that many.
 */
export function binEdges(values: readonly number[], bins = BINS): number[] {
	const positive = values.filter((v) => v > 0).sort((a, b) => a - b);
	if (!positive.length) return [];
	const edges: number[] = [];
	for (let i = 0; i < bins - 1; i++) {
		const q =
			positive[Math.min(positive.length - 1, Math.floor((i / (bins - 1)) * positive.length))]!;
		const edge = nice(q);
		if (!edges.length || edge > edges.at(-1)!) edges.push(edge);
	}
	return edges;
}

/** 0 for no reach, otherwise 1 plus the number of edges at or below the value. */
export function binOf(value: number, edges: readonly number[]): number {
	if (!(value > 0)) return 0;
	let bin = 1;
	for (const edge of edges.slice(1)) if (value >= edge) bin++;
	return bin;
}

const count = (n: number) => n.toLocaleString('en');

/** One label per bin: "none", "1–9", …, "1,200 or more". */
export function binLabels(edges: readonly number[]): string[] {
	if (!edges.length) return ['none'];
	const labels = ['none'];
	edges.forEach((edge, i) => {
		const next = edges[i + 1];
		if (next === undefined) labels.push(`${count(edge)} or more`);
		else labels.push(next - 1 > edge ? `${count(edge)}–${count(next - 1)}` : count(edge));
	});
	return labels;
}

/** Sequential, one hue: darker is more on paper, brighter is more on the dark theme. */
export const RAMP = {
	light: ['#e6e6e2', '#dbe7f5', '#b3cdea', '#82addb', '#5189c4', '#2c64a6', '#123f7a'],
	dark: ['#1d1d1b', '#16314f', '#1f4d7e', '#2f6fae', '#5593d1', '#8bb9e6', '#c9defa']
} as const;

export const isDark = () => document.documentElement.dataset.theme === 'dark';
export const ramp = (dark = isDark()) => (dark ? RAMP.dark : RAMP.light);

/** The three travel-time classes of a reached place: within 30, 60 and 90 minutes. */
export function timeClass(minutes: number): 0 | 1 | 2 {
	return minutes <= 30 ? 0 : minutes <= 60 ? 1 : 2;
}

/** Where the Lorenz points fall on a `width` by `height` box, as an SVG path. */
export function lorenzPath(points: readonly [number, number][], width: number, height: number) {
	return points
		.map(
			([x, y], i) => `${i ? 'L' : 'M'}${(x * width).toFixed(1)} ${((1 - y) * height).toFixed(1)}`
		)
		.join('');
}

export interface CantonRow {
	canton: string;
	stations: number;
	/** Median R(60) of the canton's stations. */
	median: number;
	/** The share of its stations that reach no place within 60 minutes. */
	none: number;
	share: Share;
}

const median = (values: number[]) => {
	const sorted = [...values].sort((a, b) => a - b);
	const mid = sorted.length >> 1;
	return sorted.length % 2 ? sorted[mid]! : (sorted[mid - 1]! + sorted[mid]!) / 2;
};

/** The cantons, the lowest median R(60) first. */
export function cantonRows(stations: Stations, network: Network): CantonRow[] {
	const by = new Map<string, number[]>();
	stations.canton.forEach((canton, i) => {
		if (canton) by.set(canton, [...(by.get(canton) ?? []), stations.r60[i]!]);
	});
	return [...by]
		.flatMap(([canton, r]) => {
			const share = network.cantons[canton];
			return share
				? [
						{
							canton,
							stations: r.length,
							median: median(r),
							none: r.filter((v) => v === 0).length / r.length,
							share
						}
					]
				: [];
		})
		.sort((a, b) => a.median - b.median || a.canton.localeCompare(b.canton));
}

/** The station nearest to a point within `meters`, or `null`. */
export function nearestStation(
	stations: Stations,
	lon: number,
	lat: number,
	meters: number
): number | null {
	const kmPerDegree = 111.32;
	const dx = kmPerDegree * Math.cos((lat * Math.PI) / 180);
	let best: number | null = null;
	let bestKm = meters / 1000;
	for (let i = 0; i < stations.count; i++) {
		const [x, y] = [(stations.lon[i]! - lon) * dx, (stations.lat[i]! - lat) * kmPerDegree];
		if (Math.abs(x) > bestKm || Math.abs(y) > bestKm) continue;
		const km = Math.hypot(x, y);
		if (km <= bestKm) {
			best = i;
			bestKm = km;
		}
	}
	return best;
}

/** What a click may be off by: about 14 screen pixels, in metres, at this zoom and latitude. */
export const pickRadius = (zoom: number, lat: number) =>
	14 * ((156543.03 * Math.cos((lat * Math.PI) / 180)) / 2 ** zoom);

export const percent = (share: number) =>
	share >= 0.1 ? `${(share * 100).toFixed(0)}%` : `${(share * 100).toFixed(1)}%`;

export const tauLabel = (tau: Tau) => `${tau} min`;

/**
 * The change between two cells: three bins of loss, "no change", three of gain. Orange against
 * blue, which stay apart without red and green; the sign is printed in the legend as well.
 * Brighter is a bigger change on the dark theme, darker on paper.
 */
export const DIVERGING = {
	light: ['#9c4a0b', '#d9822b', '#f2c28a', '#e6e6e2', '#a9c9ea', '#5189c4', '#123f7a'],
	dark: ['#ffb066', '#c9803c', '#6e4521', '#1d1d1b', '#1f4d7e', '#5593d1', '#c9defa']
} as const;

export const diverging = (dark = isDark()) => (dark ? DIVERGING.dark : DIVERGING.light);

/** Three edges of the size of a change, from the quantiles of the non-zero changes. */
export function diffEdges(changes: readonly number[]): number[] {
	const sizes = changes
		.map(Math.abs)
		.filter((x) => x > 0)
		.sort((a, b) => a - b);
	if (!sizes.length) return [];
	const edges: number[] = [];
	for (const q of [0, 1 / 3, 2 / 3]) {
		const edge = nice(sizes[Math.min(sizes.length - 1, Math.floor(q * sizes.length))]!);
		if (!edges.length || edge > edges.at(-1)!) edges.push(edge);
	}
	return edges;
}

/** 0-2 for a loss (largest first), 3 for none, 4-6 for a gain (smallest first). */
export function diffBin(change: number, edges: readonly number[]): number {
	if (!change || !edges.length) return 3;
	let size = 0;
	for (const edge of edges) if (Math.abs(change) >= edge) size++;
	const step = Math.max(size, 1);
	return change < 0 ? 3 - step : 3 + step;
}

const signed = (n: number) => (n > 0 ? `+${count(n)}` : n < 0 ? `−${count(-n)}` : '0');

/** Seven labels with the sign in them: "−120 or more", …, "no change", …, "+120 or more". */
export function diffLabels(edges: readonly number[]): string[] {
	if (!edges.length) return ['no change'];
	const label = (i: number, sign: 1 | -1) => {
		const from = edges[i]!;
		const to = edges[i + 1];
		const text =
			to === undefined
				? `${count(from)} or more`
				: to - 1 > from
					? `${count(from)}–${count(to - 1)}`
					: count(from);
		return `${sign > 0 ? '+' : '−'}${text}`;
	};
	const sizes = edges.map((_, i) => i);
	const losses = sizes.toReversed().map((i) => label(i, -1));
	const gains = sizes.map((i) => label(i, 1));
	// Missing bins keep the legend at seven entries.
	while (losses.length < 3) losses.unshift('');
	while (gains.length < 3) gains.push('');
	return [...losses, 'no change', ...gains];
}

export { signed };

/** "23:41", with "(+1)" when it is after midnight; `null` when there is none. */
export function clock(seconds: number | null | undefined): string | null {
	if (seconds === null || seconds === undefined) return null;
	const h = Math.floor(seconds / 3600);
	const m = Math.floor((seconds % 3600) / 60);
	return `${String(h % 24).padStart(2, '0')}:${String(m).padStart(2, '0')}${h >= 24 ? ' (+1)' : ''}`;
}

export const DAY_LABELS = { weekday: 'Mon–Fri', saturday: 'Saturday', sunday: 'Sunday' } as const;

/** A removed mode as it reads after "without". */
export const REMOVAL_LABELS = {
	bus: 'buses',
	rail: 'trains',
	tram: 'trams',
	ferry: 'ferries',
	cable: 'cable cars and funiculars'
} as const;

/** The closures that take reach from a station (a row of the table), the largest loss first. */
export function closureLosses(table: ClosureStations, row: number, slugs: readonly string[]) {
	const all = table.all[row]!;
	return slugs
		.map((slug) => ({ slug, after: table[slug]?.[row] ?? all }))
		.filter((c) => c.after < all)
		.sort((a, b) => a.after - b.after || a.slug.localeCompare(b.slug));
}

/** The modes most journeys ride, the most used first: "bus 95%, rail 62%, tram 17%". */
export const usesText = (uses: Record<string, number>, top = 3) =>
	Object.entries(uses)
		.sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
		.slice(0, top)
		.map(([mode, share]) => `${mode} ${percent(share)}`)
		.join(', ');

/** What the municipality map can be coloured by, and how a municipality's value is read. */
export const MUNICIPALITY_MEASURES = {
	r60: { label: 'Places reached in 60 min', unit: 'places', of: (m: Municipality) => m.r60 },
	dph: {
		label: 'Departures per hour, 06–22',
		unit: 'per hour',
		of: (m: Municipality) => m.dph_weekday
	},
	bus: {
		label: 'Share of departures by bus, %',
		unit: '%',
		of: (m: Municipality) => Math.round((m.share_bus ?? 0) * 100)
	},
	index: { label: 'Index, 0–100', unit: '', of: (m: Municipality) => Math.round(m.index) }
} as const;
export type MunicipalityMeasure = keyof typeof MUNICIPALITY_MEASURES;

/** A rate to one decimal below ten, whole above: "0.4", "4.5", "12". */
export const rate = (x: number) => (x < 10 ? x.toFixed(1) : Math.round(x).toString());
