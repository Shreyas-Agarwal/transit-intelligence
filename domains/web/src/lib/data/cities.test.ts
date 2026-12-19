import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const fetched = vi.fn<(url: string) => Promise<Response>>();
const REGION = { min_lat: 47.3, max_lat: 47.4, min_lon: 8.4, max_lon: 8.6 };

beforeEach(() => {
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

	it('lists the cities whose files were exported, and reads them from the API', async () => {
		fetched.mockResolvedValue(
			reply([
				{
					id: 'zurich',
					name: 'Zürich',
					region: REGION,
					analysis: true,
					delays: true,
					timetables: ['a']
				},
				{
					id: 'zurich-v1',
					name: null,
					region: null,
					analysis: false,
					delays: false,
					timetables: ['a']
				},
				{
					id: 'bern',
					name: 'Bern',
					region: REGION,
					analysis: true,
					delays: false,
					timetables: ['a']
				}
			])
		);
		const { fetchCities, dataBase } = await import('./cities');
		expect((await fetchCities()).map((c) => c.id)).toEqual(['zurich', 'bern']);
		expect(dataBase('bern')).toBe('/api/cities/bern/files');
	});

	it('says so when no city has files', async () => {
		fetched.mockResolvedValue(
			reply([
				{ id: 'zurich', name: null, region: null, analysis: false, delays: false, timetables: [] }
			])
		);
		const { fetchCities } = await import('./cities');
		await expect(fetchCities()).rejects.toThrow('No city has its map files');
	});
});

describe('with published files', () => {
	beforeEach(() => vi.stubEnv('PUBLIC_DATA_MODE', 'static'));

	it('reads the list the export wrote, and the files beside it', async () => {
		fetched.mockResolvedValue(
			reply({
				cities: [{ id: 'bern', name: 'Bern', region: REGION, analysis: true, delays: false }]
			})
		);
		const { fetchCities, dataBase } = await import('./cities');
		expect(await fetchCities()).toEqual([
			{ id: 'bern', name: 'Bern', region: REGION, analysis: true, delays: false }
		]);
		expect(fetched).toHaveBeenCalledWith('/data/cities.json');
		expect(dataBase('bern')).toBe('/data/bern');
	});
});

describe('the city to open', () => {
	const cities = ['zurich', 'bern', 'geneve'].map((id) => ({
		id,
		name: id,
		region: REGION,
		analysis: true,
		delays: true
	}));

	it.each([
		['the one in the address', 'bern', 'geneve', 'bern'],
		['else the one chosen last', 'nowhere', 'geneve', 'geneve'],
		['else the first', null, 'nowhere', 'zurich']
	])('takes %s', async (_, wanted, remembered, expected) => {
		const { pickCity } = await import('./cities');
		expect(pickCity(cities, wanted, remembered).id).toBe(expected);
	});
});
