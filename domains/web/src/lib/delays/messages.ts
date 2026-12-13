/** What the page asks the delay worker, apart from the worker itself. */
import { createTimetable, type Assumptions, type Calls, type Timetable } from './cascade.ts';
import { summarise, type Summary } from './summary.ts';

export type Request =
	| {
			type: 'load';
			calls: Calls;
			station: Int32Array;
			nextTrip: Int32Array;
			assumptions: Assumptions;
	  }
	/** Holds the departure of call `held` for `delayS` seconds. */
	| { type: 'run'; held: number; delayS: number };

export interface Results {
	load: null;
	run: Summary;
}

export type Envelope = Request & { id: number };

export function createHandler() {
	let loaded: { table: Timetable; station: Int32Array } | undefined;

	const answer = (request: Request) => {
		if (request.type === 'load') {
			const { calls, nextTrip, assumptions, station } = request;
			loaded = { table: createTimetable(calls, nextTrip, assumptions), station };
			return null;
		}
		if (!loaded) throw new Error('The timetable is not loaded yet');
		return summarise(loaded.table, loaded.station, request.held, request.delayS);
	};

	return (envelope: Envelope) => {
		try {
			return { id: envelope.id, value: answer(envelope) };
		} catch (error) {
			return { id: envelope.id, error: error instanceof Error ? error.message : String(error) };
		}
	};
}
