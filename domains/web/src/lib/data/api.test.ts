import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const INDEX = {
	format: 2,
	cities: [
		{
			id: 'zurich',
			dates: ['2026-12-09'],
			labels: {},
			pairs: [
				{ old: '2026-12-09', new: '2026-12-16', file: 'zurich/compare/a.json' },
				{
					old: '2026-12-09',
					new: '2026-12-09',
					old_timetable: 'gtfs_20260805',
					new_timetable: 'gtfs_20260808',
					file: 'zurich/compare/b.json'
				}
			]
		},
		{ id: 'bern', dates: ['2026-12-10'], labels: {}, pairs: [] }
	],
	timetables: [{ version: 'gtfs_20260808', first_date: '2025-12-14', last_date: '2026-12-12' }],
	hash: 'abc'
};

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetched = vi.fn<(url: string) => Promise<Response>>();
const urls = () => fetched.mock.calls.map(([url]) => url);

beforeEach(() => {
	// The index is remembered in the module.
	vi.resetModules();
	fetched.mockReset();
	vi.stubGlobal('fetch', fetched);
});
afterEach(() => {
	vi.unstubAllEnvs();
	vi.unstubAllGlobals();
});

describe('with the API', () => {
	beforeEach(() => vi.stubEnv('PUBLIC_DATA_MODE', ''));

	it('asks for the path as it is', async () => {
		fetched.mockResolvedValue(reply({ ok: true }));
		const { get, published } = await import('./api');
		expect(await get('/api/vehicles?city=zurich&date=2026-12-09')).toEqual({ ok: true });
		expect(await published('zurich')).toBeNull();
		expect(urls()).toEqual(['/api/vehicles?city=zurich&date=2026-12-09']);
	});

	it('passes on what the API says is wrong', async () => {
		fetched.mockResolvedValue(reply({ detail: 'No timetable covers it' }, 422));
		const { get } = await import('./api');
		await expect(get('/api/compare')).rejects.toThrow('No timetable covers it');
	});
});

describe('with published files', () => {
	beforeEach(() => {
		vi.stubEnv('PUBLIC_DATA_MODE', 'static');
		fetched.mockImplementation(async (url) =>
			reply(url.endsWith('index.json') ? INDEX : { from: url })
		);
	});

	it('reads the files the index names, reading the index once', async () => {
		const { get } = await import('./api');
		expect(await get('/api/timetables')).toEqual(INDEX.timetables);
		expect(await get('/api/vehicles?city=zurich&date=2026-12-09')).toEqual({
			from: '/data/published/zurich/run/2026-12-09.json?v=abc'
		});
		expect(await get('/api/compare?city=zurich&old=2026-12-09&new=2026-12-16')).toEqual({
			from: '/data/published/zurich/compare/a.json?v=abc'
		});
		const named =
			'/api/compare?city=zurich&old=2026-12-09&new=2026-12-09' +
			'&old_timetable=gtfs_20260805&new_timetable=gtfs_20260808';
		expect(await get(named)).toEqual({
			from: '/data/published/zurich/compare/b.json?v=abc'
		});
		expect(urls().filter((url) => url.endsWith('index.json'))).toHaveLength(1);
	});

	it('offers each city its own dates', async () => {
		const { get, published } = await import('./api');
		expect(await get('/api/vehicles?city=bern&date=2026-12-10')).toEqual({
			from: '/data/published/bern/run/2026-12-10.json?v=abc'
		});
		expect((await published('bern'))?.dates).toEqual(['2026-12-10']);
		await expect(published('geneve')).rejects.toThrow('not in the published data');
	});

	it.each([
		'/api/vehicles?city=zurich&date=2026-12-10',
		'/api/vehicles?date=2026-12-09',
		'/api/vehicles?city=geneve&date=2026-12-09',
		'/api/compare?city=zurich&old=2026-12-16&new=2026-12-09',
		'/api/compare?city=zurich&old=2026-12-09&new=2026-12-09'
	])('asks for no file that was not published: %s', async (path) => {
		const { get } = await import('./api');
		await expect(get(path)).rejects.toThrow('not in the published data');
		expect(urls()).toEqual(['/data/published/index.json']);
	});

	it('says so when the index is missing, and tries again later', async () => {
		fetched.mockResolvedValueOnce(new Response('<html>', { status: 404 }));
		const { get } = await import('./api');
		await expect(get('/api/timetables')).rejects.toThrow('could not be loaded');
		expect(await get('/api/timetables')).toEqual(INDEX.timetables);
	});

	it('says so when a file is missing', async () => {
		const { get } = await import('./api');
		await get('/api/timetables');
		fetched.mockResolvedValueOnce(new Response('<html>', { status: 404 }));
		await expect(get('/api/vehicles?city=zurich&date=2026-12-09')).rejects.toThrow(
			'could not be loaded'
		);
	});

	it('refuses a format it does not know', async () => {
		fetched.mockResolvedValue(reply({ ...INDEX, format: 1 }));
		const { published } = await import('./api');
		await expect(published('zurich')).rejects.toThrow('could not be loaded');
	});
});
