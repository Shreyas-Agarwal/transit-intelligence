/** What the home page quotes of each city; `export_web --facts` writes `facts.json`. */
import all from './facts.json';

export interface Facts {
	snapshot: string;
	contract_version: string;
	stations: number;
	edges: number;
	weight_rows: number;
	static_snapshots: number;
	first_snapshot: string;
	last_snapshot: string;
	/** Only for a city with its analysis exported. */
	weak_points?: { walk_m: number; stations_cut: number; stations: number };
	/** Only for a city with its delay simulation exported. */
	delay_date?: string;
	holds?: { hour: number; reaching_nobody: { minutes: number; share: number }[] };
}

const byCity: Record<string, Facts> = all;

/** The city's facts, or else the first city's, which is what the pages are built with. */
export function factsFor(id: string): Facts {
	return byCity[id] ?? Object.values(byCity)[0]!;
}
