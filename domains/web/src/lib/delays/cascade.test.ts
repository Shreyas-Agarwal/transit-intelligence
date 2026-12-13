import { describe, expect, it } from 'vitest';

import fixture from '../../../../ingestion/transform/tests/fixtures/cascade.json';
import { createTimetable, NONE } from './cascade.ts';

describe('the delay cascade agrees with the Python simulation', () => {
	it.each(fixture.timetables.map((t, index) => ({ ...t, index })))(
		'on shared timetable $index',
		({ calls, blocks, cases }) => {
			const column = (at: number) => Int32Array.from(calls, (c) => c[at]!);
			const nextTrip = new Int32Array(Math.max(...calls.map((c) => c[0]!)) + 1).fill(NONE);
			for (const [from, to] of blocks) nextTrip[from!] = to!;
			const table = createTimetable(
				{
					trip: column(0),
					platform: column(1),
					arrival: column(2),
					departure: column(3),
					lane: column(4)
				},
				nextTrip,
				fixture.assumptions
			);

			for (const { held, delay_s, late } of cases) {
				const found = table
					.simulate(held, delay_s)
					.sort((a, b) => a.call - b.call)
					.map((e) => [e.call, e.arrival, e.departure, e.waited, e.queued]);
				expect(found, `call ${held} held ${delay_s} s`).toEqual(late);
			}
		}
	);
});
