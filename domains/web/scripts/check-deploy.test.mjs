import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

import { check } from './check-deploy.mjs';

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
let root;
const put = async (file, text) => {
	await mkdir(dirname(join(root, file)), { recursive: true });
	await writeFile(join(root, file), text);
};
const add = async (file, bytes, start = '') => {
	await mkdir(dirname(join(root, file)), { recursive: true });
	const content = Buffer.alloc(bytes);
	content.write(start);
	await writeFile(join(root, file), content);
};

beforeAll(async () => {
	root = await mkdtemp(join(tmpdir(), 'deploy-'));
	for (const file of [
		'network.html',
		'analysis.html',
		'delays.html',
		'robots.txt',
		'sitemap.xml',
		...CITY_FILES.map((file) => `data/bern/${file}`)
	]) {
		await add(file, 10, file.endsWith('.html') ? '<h1>' : '');
	}
	await put('data/cities.json', '{"cities":[{"id":"bern","analysis":true,"delays":true}]}');
});
afterAll(() => rm(root, { recursive: true }));

describe('check', () => {
	it('refuses a build without the published data', async () => {
		await expect(check(root)).rejects.toThrow('data/published/index.json');
	});

	it('refuses a city that is not in the published data, or has lost a file', async () => {
		await put('data/published/index.json', '{"cities":[]}');
		await expect(check(root)).rejects.toThrow('bern in data/published/index.json');
		await put('data/published/index.json', '{"cities":[{"id":"bern"}]}');
		await rm(join(root, 'data/bern/cuts.parquet'));
		await expect(check(root)).rejects.toThrow('data/bern/cuts.parquet');
		await add('data/bern/cuts.parquet', 10);
	});

	it('asks only for the map of a city exported without analysis or delays', async () => {
		await put('data/cities.json', '{"cities":[{"id":"bern","analysis":false,"delays":false}]}');
		await rm(join(root, 'data/bern/cuts.parquet'));
		await put('data/published/index.json', '{"cities":[{"id":"bern"}]}');
		await check(root);
		await put('data/cities.json', '{"cities":[{"id":"bern","analysis":true,"delays":true}]}');
		await add('data/bern/cuts.parquet', 10);
	});

	it('refuses a page built without its content', async () => {
		await add('delays.html', 10);
		await expect(check(root)).rejects.toThrow('delays.html was built without its content');
		await add('delays.html', 10, '<h1>');
	});

	it('adds up every file and refuses too many', async () => {
		await put('data/published/index.json', '{"cities":[{"id":"bern"}]}');
		await add('data/published/pad.bin', 999_000);
		const size = await check(root);
		expect(size).toBeGreaterThan(0.99);
		expect(size).toBeLessThan(1.01);
		await expect(check(root, 0.5)).rejects.toThrow('over the 0.5 MB limit');
	});
});
