import type { Handle } from '@sveltejs/kit/hooks';

import { headTags } from '#lib/pages.ts';

// Runs while the pages are prerendered. The tags go into the HTML itself because
// the map pages render nothing on the server.
export const handle: Handle = ({ event, resolve }) =>
	resolve(event, {
		transformPageChunk: ({ html }) =>
			html.replace('</head>', `${headTags(event.url.pathname)}\n</head>`)
	});
