import { expect, it } from 'vitest';

import { placeLabels } from './labels';

it('keeps names in priority order, dropping those off screen or on top of another', () => {
	const placed = placeLabels(
		[
			{ name: 'busiest', x: 100, y: 100 },
			{ name: 'crowded', x: 150, y: 110 },
			{ name: 'outside', x: -5, y: 100 },
			{ name: 'below', x: 100, y: 200 },
			{ name: 'over the limit', x: 500, y: 300 }
		],
		800,
		600,
		2
	);

	expect(placed.map((p) => p.name)).toEqual(['busiest', 'below']);
});
