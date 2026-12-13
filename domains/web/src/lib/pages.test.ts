import { describe, expect, it } from 'vitest';

import robots from '../../static/robots.txt?raw';
import sitemap from '../../static/sitemap.xml?raw';
import { headTags, PAGES, SITE_URL } from './pages.ts';

describe('pages', () => {
	it('lists every page in the sitemap', () => {
		const listed = [...sitemap.matchAll(/<loc>([^<]*)<\/loc>/g)].map((m) => m[1]);
		expect(listed).toEqual(PAGES.map((p) => `${SITE_URL}${p.path}`));
	});

	it('points robots at the sitemap', () => {
		expect(robots).toContain(`Sitemap: ${SITE_URL}/sitemap.xml`);
	});

	it('gives a title only to a page drawn in the browser', () => {
		expect(headTags('/')).not.toContain('<title>');
		expect(headTags('/delays')).toContain('<title>Delays — Transit Intelligence</title>');
		expect(headTags('/delays')).toContain(`href="${SITE_URL}/delays"`);
		expect(headTags('/nothing')).toBe('');
	});
});
