/** The page's side of a worker: each request is a promise. */

type Reply = { id: number } & ({ value: unknown } | { error: string });

export function createClient<Request, Results>(worker: Worker, name: string) {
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
	worker.onerror = (event) => failAll(new Error(event.message || `The ${name} worker failed`));

	return {
		ask<T extends keyof Results & string>(request: Request & { type: T }): Promise<Results[T]> {
			const id = ++last;
			return new Promise<Results[T]>((resolve, reject) => {
				waiting.set(id, { resolve, reject });
				worker.postMessage({ ...request, id });
			});
		},
		close() {
			worker.terminate();
			failAll(new Error(`The ${name} was closed`));
		}
	};
}
