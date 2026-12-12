import { describe, expect, it } from 'vitest';

import { inRing, isRing, simplify, stitch } from './geometry.mjs';

describe('stitch', () => {
	it('joins pieces given in any order and direction into one ring', () => {
		const chains = stitch([
			[
				[0, 0],
				[1, 0]
			],
			[
				[0, 1],
				[1, 1]
			],
			[
				[1, 1],
				[1, 0]
			],
			[
				[0, 1],
				[0, 0]
			]
		]);
		expect(chains).toHaveLength(1);
		expect(isRing(chains[0])).toBe(true);
		expect(chains[0]).toHaveLength(5);
	});

	it('leaves separate lines apart and open', () => {
		const chains = stitch([
			[
				[0, 0],
				[1, 0]
			],
			[
				[5, 5],
				[6, 5]
			]
		]);
		expect(chains).toHaveLength(2);
		expect(chains.some(isRing)).toBe(false);
	});
});

describe('simplify', () => {
	it('drops points within the tolerance and keeps corners', () => {
		const line = [
			[8, 47],
			[8.001, 47.000001],
			[8.002, 47],
			[8.002, 47.002]
		];
		expect(simplify(line, 10)).toEqual([line[0], line[2], line[3]]);
	});

	it('keeps the shape of a closed ring', () => {
		const ring = [
			[8, 47],
			[8.01, 47],
			[8.01, 47.01],
			[8, 47]
		];
		expect(simplify(ring, 10)).toEqual(ring);
	});
});

describe('inRing', () => {
	it('tells inside from outside', () => {
		const ring = [
			[0, 0],
			[2, 0],
			[2, 2],
			[0, 2],
			[0, 0]
		];
		expect(inRing([1, 1], ring)).toBe(true);
		expect(inRing([3, 1], ring)).toBe(false);
	});
});
