import type { Handle } from '@sveltejs/kit/hooks';

import { headTags } from '#lib/pages.ts';

// Runs while the pages are prerendered, so the tags are in the HTML that crawlers fetch.
export const handle: Handle = ({ event, resolve }) =>
	resolve(event, {
		transformPageChunk: ({ html }) =>
			html.replace('</head>', `${headTags(event.url.pathname)}\n</head>`)
	});
