/** One calendar day of a city's network, from the API (ADR 0019). */
import { get } from './api';
import type { Edge } from './network';

export interface Link {
	source: number;
	target: number;
	mode: string;
	trips: number;
}

interface NetworkDay {
	date: string;
	links: Link[];
}

export function loadNetworkDay(city: string, date: string): Promise<NetworkDay> {
	return get(`/api/network?${new URLSearchParams({ city, date })}`);
}

/** Trips on each edge by edge key, under the mode filter; links the map has no edge for are left out. */
export function tripsByEdge(edges: Edge[], links: Link[], mode: string): Map<number, number> {
	const keys = new Map(edges.map((e) => [`${e.source}:${e.target}:${e.mode}`, e]));
	const trips = new Map<number, number>();
	for (const link of links) {
		const edge = keys.get(`${link.source}:${link.target}:${link.mode}`);
		if (edge && (mode === 'all' || edge.mode === mode)) trips.set(edge.key, link.trips);
	}
	return trips;
}
