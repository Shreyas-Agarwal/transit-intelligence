/**
 * Build the map's context layer (water, city and country borders) from
 * OpenStreetMap, once, into static/context/context.geojson, which is committed
 * (ADR 0018). Neither the site nor CI calls OpenStreetMap.
 *
 *   node scripts/fetch-context.mjs [--cache DIR]
 *
 * With --cache, replies are saved in DIR and reused, to spare the public server.
 */
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { parseArgs } from 'node:util';

import { inRing, isRing, simplify, stitch } from './geometry.mjs';

const API = 'https://overpass-api.de/api/interpreter';
const OUT = new URL('../static/context/context.geojson', import.meta.url);

/** south,west,north,east. NETWORK covers every station; WATER is Switzerland and around. */
const NETWORK = '45.8,2.3,53.6,14.5';
const WATER = '45.8,5.9,47.9,10.6';
const RIVERS = 'Aare|Glatt|Limmat|Linth|Reuss|Rhein|Sihl|Thur|Töss';

const QUERIES = {
	borders: `rel["boundary"="administrative"]["admin_level"="2"](${NETWORK});way(r)(${NETWORK});`,
	city: 'rel["boundary"="administrative"]["admin_level"="8"]["wikidata"="Q72"];',
	lakes: `(rel["natural"="water"]["water"~"^(lake|reservoir)$"](${WATER})(if:length()>8000);way["natural"="water"]["water"~"^(lake|reservoir)$"](${WATER})(if:length()>5000););`,
	rivers: `way["waterway"="river"]["name"~"^(${RIVERS})$"](${WATER});`
};

/** Finer around Zurich, where the map is read up close. Metres. */
const tolerance = (points) =>
	points.some(([lon, lat]) => lon > 8.35 && lon < 8.85 && lat > 47.2 && lat < 47.55) ? 12 : 120;

const { values } = parseArgs({ options: { cache: { type: 'string' } } });

async function query(name) {
	const file = values.cache && join(values.cache, `${name}.json`);
	if (file) {
		const cached = await readFile(file, 'utf8').catch(() => null);
		if (cached) return JSON.parse(cached).elements;
	}
	const reply = await fetch(API, {
		method: 'POST',
		headers: { 'User-Agent': 'map-context-fetcher/1.0' },
		body: new URLSearchParams({ data: `[out:json][timeout:180];${QUERIES[name]}out geom;` })
	});
	if (!reply.ok) throw new Error(`${name}: ${reply.status} ${reply.statusText}`);
	const text = await reply.text();
	const body = JSON.parse(text);
	// Overpass reports a timed-out or oversized query with status 200 and a remark.
	if (body.remark) throw new Error(`${name}: ${body.remark}`);
	if (file) await writeFile(file, text);
	return body.elements;
}

const points = (geometry) => geometry.map(({ lon, lat }) => [lon, lat]);
const tidy = (line) =>
	simplify(line, tolerance(line)).map((p) => p.map((v) => Math.round(v * 1e5) / 1e5));
const feature = (kind, type, coordinates) => ({
	type: 'Feature',
	properties: { kind },
	geometry: { type, coordinates }
});

/** Closed, simplified rings from the member ways of one role. */
function rings(ways, what) {
	const chains = stitch(ways);
	const open = chains.filter((chain) => !isRing(chain)).length;
	if (open) console.warn(`${what}: ${open} unclosed ring(s) left out`);
	return chains.filter(isRing).map(tidy).filter(isRing);
}

/** A lake relation or way as polygons, each island assigned to the water around it. */
function polygons(element) {
	if (element.type === 'way') {
		return rings([points(element.geometry)], `way ${element.id}`).map((ring) => [ring]);
	}
	const what = element.tags?.name ?? `relation ${element.id}`;
	const ways = (role) =>
		element.members
			.filter((m) => m.type === 'way' && m.role === role && m.geometry)
			.map((m) => points(m.geometry));
	const shells = rings(ways('outer'), what).map((ring) => [ring]);
	for (const hole of rings(ways('inner'), what)) {
		shells.find(([shell]) => inRing(hole[0], shell))?.push(hole);
	}
	return shells;
}

if (values.cache) await mkdir(values.cache, { recursive: true });
// One request at a time: the server is shared.
const borders = await query('borders');
const city = await query('city');
const lakes = await query('lakes');
const rivers = await query('rivers');

const lines = (elements) => stitch(elements.map((way) => points(way.geometry))).map(tidy);
const water = lakes.flatMap(polygons);
const features = [
	feature('lake', 'MultiPolygon', water),
	feature('river', 'MultiLineString', lines(rivers)),
	// Sea borders would draw lines across open water.
	feature(
		'border',
		'MultiLineString',
		lines(borders.filter((way) => way.tags?.maritime !== 'yes'))
	),
	feature('city', 'MultiLineString', city.flatMap(polygons).flat())
];
for (const f of features) {
	if (!f.geometry.coordinates.length) throw new Error(`nothing found for ${f.properties.kind}`);
}

await mkdir(new URL('.', OUT), { recursive: true });
const collection = {
	type: 'FeatureCollection',
	attribution: '© OpenStreetMap contributors, ODbL 1.0',
	fetched: new Date().toISOString().slice(0, 10),
	features
};
await writeFile(OUT, JSON.stringify(collection) + '\n');
for (const f of features) {
	console.log(f.properties.kind, f.geometry.coordinates.length, JSON.stringify(f).length, 'bytes');
}
