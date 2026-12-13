import { createClient } from '../worker-client.ts';
import type { Request, Results } from './messages.ts';

export const startAnalysis = () =>
	createClient<Request, Results>(
		new Worker(new URL('./analysis.worker.ts', import.meta.url), { type: 'module' }),
		'analysis'
	);
