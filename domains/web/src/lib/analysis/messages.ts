/** What the page asks of the analysis worker, and how it answers. */
import { createSimulator, type Simulator } from './closure.ts';
import type { Ride, Scenario, Station, Walk } from './graph.ts';

export type Request =
	/** The rows of one context, as the queries in `queries.ts` return them. */
	| { type: 'load'; stations: Station[]; rides: Ride[]; walks: Walk[] }
	| { type: 'impact'; scenario: Scenario }
	| { type: 'shuttles'; scenario: Scenario }
	| { type: 'reopen'; scenario: Scenario };

export interface Results {
	load: { stations: number };
	impact: ReturnType<Simulator['impact']>;
	shuttles: ReturnType<Simulator['suggestShuttles']>;
	reopen: ReturnType<Simulator['reopeningOrder']>;
}

export type Envelope = Request & { id: number };
export type Reply = { id: number } & ({ value: unknown } | { error: string });

/** The worker's side: keeps the loaded context between requests. */
export function createHandler(): (message: Envelope) => Reply {
	let simulator: Simulator | undefined;
	const loaded = () => {
		if (!simulator) throw new Error('No network loaded');
		return simulator;
	};
	const answer = (request: Request): Results[Request['type']] => {
		switch (request.type) {
			case 'load':
				simulator = createSimulator(request.stations, request.rides, request.walks);
				return { stations: simulator.stations };
			case 'impact':
				return loaded().impact(request.scenario);
			case 'shuttles':
				return loaded().suggestShuttles(request.scenario);
			case 'reopen':
				return loaded().reopeningOrder(request.scenario);
		}
	};
	return (message) => {
		try {
			return { id: message.id, value: answer(message) };
		} catch (error) {
			return { id: message.id, error: error instanceof Error ? error.message : String(error) };
		}
	};
}
