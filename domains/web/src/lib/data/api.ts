/** Requests to the API (domains/api), served under `/api`. */
export async function get<T>(path: string): Promise<T> {
	const unreachable = 'The service could not be reached.';
	const response = await fetch(path).catch(() => {
		throw new Error(unreachable);
	});
	if (response.ok) return (await response.json()) as T;
	const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
	throw new Error(typeof body?.detail === 'string' ? body.detail : unreachable);
}
