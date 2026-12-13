/** The delay experiments, as the export writes them. */

/** `[station, departures, passed on per hold, share landing, landing per departure]` */
export type PlaceRow = [number, number, number, number, number];

export interface Profiles {
	cases: number;
	/** The hour the delay lengths were compared in. */
	duration_hour: number;
	/** The delay the hours, positions and places are compared at. */
	reference_s: number;
	duration: {
		delay_s: number;
		passed_on_min: number;
		trips_hit: number;
		share_reaching_nobody: number;
	}[];
	/** Other trips hit by a tram held in each third of its trip. */
	position: { start: number; middle: number; end: number };
	/** `[hour, other trips hit]` */
	time: [number, number][];
	places: Record<string, PlaceRow[]>;
}

export type Measure = 'source' | 'sink' | 'perDeparture';

const COLUMN: Record<Measure, 2 | 3 | 4> = { source: 2, sink: 3, perDeparture: 4 };

export interface Ranked {
	station: number;
	departures: number;
	value: number;
}

/** The stations of one hour, the highest first. */
export function ranked(rows: PlaceRow[], measure: Measure): Ranked[] {
	const column = COLUMN[measure];
	return rows
		.map((row) => ({ station: row[0], departures: row[1], value: row[column] }))
		.sort((a, b) => b.value - a.value || a.station - b.station);
}

/** How each measure reads in a list. */
export function shown(value: number, measure: Measure): string {
	return measure === 'sink'
		? `${(value * 100).toFixed(1)}%`
		: value.toFixed(measure === 'source' ? 1 : 0);
}
