/** The page's side of the analysis worker: each request is a promise. */
import type { Envelope, Reply, Request, Results } from './messages.ts';

export function startAnalysis() {
	const worker = new Worker(new URL('./analysis.worker.ts', import.meta.url), { type: 'module' });
	const waiting = new Map<
		number,
		{ resolve: (value: never) => void; reject: (error: Error) => void }
	>();
	let last = 0;

	const failAll = (error: Error) => {
		for (const { reject } of waiting.values()) reject(error);
		waiting.clear();
	};
	worker.onmessage = ({ data }: MessageEvent<Reply>) => {
		const request = waiting.get(data.id);
		waiting.delete(data.id);
		if ('error' in data) request?.reject(new Error(data.error));
		else request?.resolve(data.value as never);
	};
	worker.onerror = (event) => failAll(new Error(event.message || 'The analysis worker failed'));

	return {
		ask<T extends Request['type']>(request: Request & { type: T }): Promise<Results[T]> {
			const id = ++last;
			return new Promise<Results[T]>((resolve, reject) => {
				waiting.set(id, { resolve, reject });
				worker.postMessage({ ...request, id } satisfies Envelope);
			});
		},
		close() {
			worker.terminate();
			failAll(new Error('The analysis was closed'));
		}
	};
}
