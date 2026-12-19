import { describe, expect, it } from 'vitest';

import robots from '../../static/robots.txt?raw';
import sitemap from '../../static/sitemap.xml?raw';
import { headTags, PAGES, SITE_URL } from './pages.ts';

describe('pages', () => {
	it('lists every page in the sitemap', () => {
		const listed = [...sitemap.matchAll(/<loc>([^<]*)<\/loc>/g)].map((m) => m[1]);
		expect(listed).toEqual(PAGES.filter((p) => !p.api).map((p) => `${SITE_URL}${p.path}`));
	});

	it('points robots at the sitemap', () => {
		expect(robots).toContain(`Sitemap: ${SITE_URL}/sitemap.xml`);
	});

	it('gives every page the share image, as a large card', () => {
		for (const { path } of PAGES) {
			expect(headTags(path)).toContain(`property="og:image" content="${SITE_URL}/og.png"`);
			expect(headTags(path)).toContain('name="twitter:card" content="summary_large_image"');
		}
	});

	it('tags a page without giving it a second title', () => {
		expect(headTags('/delays')).not.toContain('<title>');
		expect(headTags('/delays')).toContain(`href="${SITE_URL}/delays"`);
		expect(headTags('/nothing')).toBe('');
	});
});
