/** The city the visitor is looking at, shared by every page. */
import { SvelteURL, SvelteURLSearchParams } from 'svelte/reactivity';

import { fetchCities, pickCity, type CityEntry } from './data/cities';

const KEY = 'city';

export const city = $state({
	id: '',
	name: '',
	analysis: true,
	delays: true,
	cities: [] as CityEntry[]
});

let loading: Promise<CityEntry> | undefined;

/** Loads the list once and settles on a city; pages ask for their data after it. */
export function ensureCity(): Promise<CityEntry> {
	loading ??= fetchCities()
		.then((cities) => {
			const chosen = pickCity(
				cities,
				new SvelteURLSearchParams(location.search).get(KEY),
				localStorage.getItem(KEY)
			);
			city.cities = cities;
			city.id = chosen.id;
			city.name = chosen.name;
			city.analysis = chosen.analysis;
			city.delays = chosen.delays;
			return chosen;
		})
		.catch((error: unknown) => {
			// Not remembered, so that the next page tries again.
			loading = undefined;
			throw error;
		});
	return loading;
}

/** Another city's pages open afresh: each page loads one city's data once. */
export function switchCity(id: string): void {
	localStorage.setItem(KEY, id);
	const url = new SvelteURL(location.href);
	url.searchParams.set(KEY, id);
	location.assign(url);
}
