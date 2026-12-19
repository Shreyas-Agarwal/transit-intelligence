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
	'data/cities.json',
	'data/published/index.json'
];
// What each city of `data/cities.json` must have, as `export_web` writes it.
const CITY_FILES = [
	'meta.json',
	'nodes.parquet',
	'edges.parquet',
	'weights.parquet',
	'walks.parquet',
	'contexts.parquet',
	'cuts.parquet',
	'delay.json',
	'delay_calls.parquet',
	'delay_trips.parquet',
	'delay_stations.parquet'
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
	const cities = JSON.parse(await readFile(join(root, 'data/cities.json'), 'utf8')).cities.map(
		(city) => city.id
	);
	const published = JSON.parse(await readFile(join(root, 'data/published/index.json'), 'utf8'));
	const offered = new Set(published.cities.map((city) => city.id));
	const lacking = cities.flatMap((id) => [
		...CITY_FILES.filter((file) => !sizes.has(`data/${id}/${file}`)).map(
			(file) => `data/${id}/${file}`
		),
		...(offered.has(id) ? [] : [`${id} in data/published/index.json`])
	]);
	if (lacking.length) throw new Error(`The build lacks ${lacking.join(', ')}`);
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
