import { createClient } from '../worker-client.ts';
import type { Request, Results } from './messages.ts';

export const startDelays = () =>
	createClient<Request, Results>(
		new Worker(new URL('./delays.worker.ts', import.meta.url), { type: 'module' }),
		'simulation'
	);
