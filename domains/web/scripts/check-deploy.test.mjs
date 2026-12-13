import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';

import { check } from './check-deploy.mjs';

let root;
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
		'data/meta.json',
		'data/walks.parquet',
		'data/contexts.parquet',
		'data/cuts.parquet',
		'data/delay.json',
		'data/delay_calls.parquet',
		'data/delay_trips.parquet',
		'data/delay_stations.parquet'
	]) {
		await add(file, 10, file.endsWith('.html') ? '<h1>' : '');
	}
});
afterAll(() => rm(root, { recursive: true }));

describe('check', () => {
	it('refuses a build without the published data', async () => {
		await expect(check(root)).rejects.toThrow('data/published/index.json');
	});

	it('refuses a page built without its content', async () => {
		await add('data/published/index.json', 10);
		await add('delays.html', 10);
		await expect(check(root)).rejects.toThrow('delays.html was built without its content');
		await add('delays.html', 10, '<h1>');
	});

	it('adds up every file and refuses too many', async () => {
		await add('data/published/index.json', 999_870);
		expect(await check(root)).toBe(1);
		await expect(check(root, 0.5)).rejects.toThrow('over the 0.5 MB limit');
	});
});
