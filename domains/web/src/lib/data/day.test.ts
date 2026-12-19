import { expect, it } from 'vitest';

import { tripsByEdge } from './day';

const edge = (key: number, source: number, target: number, mode: string) => ({
	key,
	source,
	target,
	mode,
	coordinates: [] as [number, number][]
});
const EDGES = [edge(1, 10, 20, 'rail'), edge(2, 20, 10, 'rail'), edge(3, 10, 20, 'bus')];

it('puts each link on the edge of its stations and mode, in its own direction', () => {
	const links = [
		{ source: 10, target: 20, mode: 'rail', trips: 5 },
		{ source: 20, target: 10, mode: 'rail', trips: 2 },
		{ source: 10, target: 20, mode: 'bus', trips: 9 }
	];
	expect(tripsByEdge(EDGES, links, 'all')).toEqual(
		new Map([
			[1, 5],
			[2, 2],
			[3, 9]
		])
	);
});

it('keeps one mode, and leaves out a link the map has no edge for', () => {
	const links = [
		{ source: 10, target: 20, mode: 'rail', trips: 5 },
		{ source: 10, target: 20, mode: 'bus', trips: 9 },
		{ source: 30, target: 40, mode: 'rail', trips: 1 }
	];
	expect(tripsByEdge(EDGES, links, 'rail')).toEqual(new Map([[1, 5]]));
});
