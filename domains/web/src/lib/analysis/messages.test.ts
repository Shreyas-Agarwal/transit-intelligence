import { expect, it } from 'vitest';

import { createHandler } from './messages.ts';

const nothing = { stations: [], links: [], shuttles: [] };

it('answers in the loaded context, and says when there is none', () => {
	const handle = createHandler();
	const stations = [1, 2].map((key) => ({ key, lat: 47, lon: 8 + key * 0.002, inside: true }));
	const rides = [
		{ source: 1, target: 2, seconds: 60 },
		{ source: 2, target: 1, seconds: 60 }
	];

	expect(handle({ id: 1, type: 'impact', scenario: nothing })).toEqual({
		id: 1,
		error: 'No network loaded'
	});
	expect(handle({ id: 2, type: 'load', stations, rides, walks: [] })).toEqual({
		id: 2,
		value: { stations: 2 }
	});
	expect(handle({ id: 3, type: 'impact', scenario: nothing })).toMatchObject({
		id: 3,
		value: { unreachable: 0, cutOff: [] }
	});
});
