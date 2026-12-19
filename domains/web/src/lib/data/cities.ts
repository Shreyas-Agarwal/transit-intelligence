/** The cities the site offers, and where each one's map files are (ADR 0023). */
import { get, isPublished } from './api';

export interface Region {
	min_lat: number;
	max_lat: number;
	min_lon: number;
	max_lon: number;
}

export interface CityEntry {
	id: string;
	name: string;
	region: Region;
	/** Whether the analysis page, and the delay page, have their files for this city. */
	analysis: boolean;
	delays: boolean;
}

interface Listed {
	id: string;
	name: string | null;
	region: Region | null;
	analysis: boolean;
	delays: boolean;
}

/** The folder of a city's map files: served by the API, or, in a static build, as files. */
export const dataBase = (id: string): string =>
	isPublished() ? `/data/${id}` : `/api/cities/${encodeURIComponent(id)}/files`;

/** Every city with map files, the site's default first. */
export async function fetchCities(): Promise<CityEntry[]> {
	let listed: Listed[];
	if (isPublished()) {
		const response = await fetch('/data/cities.json');
		if (!response.ok) throw new Error('The list of cities could not be loaded.');
		listed = ((await response.json()) as { cities: Listed[] }).cities;
	} else {
		listed = await get<Listed[]>('/api/cities');
	}
	const cities = listed.flatMap((c) =>
		c.name && c.region ? [{ ...c, name: c.name, region: c.region }] : []
	);
	if (!cities.length) throw new Error('No city has its map files exported yet.');
	return cities.map(({ id, name, region, analysis, delays }) => ({
		id,
		name,
		region,
		analysis,
		delays
	}));
}

/** The city to open: the one in the address, else the last one chosen, else the first. */
export function pickCity(cities: CityEntry[], wanted: string | null, remembered: string | null) {
	const first = cities[0]!;
	return cities.find((c) => c.id === wanted) ?? cities.find((c) => c.id === remembered) ?? first;
}
