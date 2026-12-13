/**
 * Refuses a deployment that would be incomplete or too large (ADR 0020).
 * `node scripts/check-deploy.mjs <built site> [max MB]`
 */
import { readdir, readFile, stat } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

// Vercel Hobby: the most a CLI deployment may upload.
export const MAX_MB = 100;
// Each must be prerendered with its heading, so that crawlers find something to read.
const PAGES = ['network.html', 'analysis.html', 'delays.html'];
const NEEDED = [
	...PAGES,
	'robots.txt',
	'sitemap.xml',
	'data/meta.json',
	'data/walks.parquet',
	'data/contexts.parquet',
	'data/cuts.parquet',
	'data/delay.json',
	'data/delay_calls.parquet',
	'data/delay_trips.parquet',
	'data/delay_stations.parquet',
	'data/published/index.json'
];

export async function check(root, maxMb = MAX_MB) {
	const sizes = new Map();
	for (const entry of await readdir(root, { recursive: true, withFileTypes: true })) {
		if (!entry.isFile()) continue;
		const path = join(entry.parentPath, entry.name);
		sizes.set(path.slice(join(root, '/').length), (await stat(path)).size);
	}
	const missing = NEEDED.filter((file) => !sizes.has(file));
	if (missing.length) throw new Error(`The build lacks ${missing.join(', ')}`);
	for (const page of PAGES) {
		if (!(await readFile(join(root, page), 'utf8')).includes('<h1')) {
			throw new Error(`${page} was built without its content`);
		}
	}
	const megabytes = [...sizes.values()].reduce((sum, size) => sum + size, 0) / 1e6;
	if (megabytes > maxMb) {
		throw new Error(`The build is ${megabytes.toFixed(1)} MB, over the ${maxMb} MB limit`);
	}
	return megabytes;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
	const [root = 'build', max] = process.argv.slice(2);
	try {
		const megabytes = await check(root, max ? Number(max) : MAX_MB);
		console.log(`${root}: ${megabytes.toFixed(1)} MB`);
	} catch (error) {
		console.error(`check-deploy: ${error.message}`);
		process.exit(1);
	}
}
