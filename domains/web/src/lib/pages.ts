/** What search engines and link previews are told about each page. */
export const SITE_URL = 'https://transit.agarwal.systems';

export interface Page {
	path: string;
	title: string;
	description: string;
	/** Reads its data from the API, which the published site does not have: not in the sitemap. */
	api?: true;
}

export const PAGES: Page[] = [
	{
		path: '/',
		title: 'Transit Intelligence',
		description:
			'Zurich public transport as a weighted network: explore the timetable, its weak points and how one delay spreads.'
	},
	{
		path: '/network',
		title: 'Network — Transit Intelligence',
		description:
			'Map of Zurich’s public transport network from the timetable: trips by mode, time of day and weekday, and what changed between two dates.'
	},
	{
		path: '/analysis',
		title: 'Analysis — Transit Intelligence',
		description:
			'Which stations and links in Zurich’s public transport network are single points of failure, and what closing them does to journeys.'
	},
	{
		path: '/access',
		title: 'Access — Transit Intelligence',
		description:
			'How many places each station in Switzerland reaches within 30, 60 and 90 minutes by public transport, how that changes with the time of day and the day of the week, and how unevenly it is spread over the country.',
		api: true
	},
	{
		path: '/access/municipalities',
		title: 'Municipalities — Transit Intelligence',
		description:
			'How often public transport departs from each Swiss municipality, by which modes, and which municipalities reach the fewest places: the timetable only, with no population weighting.',
		api: true
	},
	{
		path: '/delays',
		title: 'Delays — Transit Intelligence',
		description:
			'Hold one tram or bus on Zurich’s timetable and watch the delay spread to other trips. A simulation, not live data.'
	}
];

/** The share image, `static/og.png`: the network around Zurich, one size for every page. */
const IMAGE = {
	url: `${SITE_URL}/og.png`,
	alt: 'Transit Intelligence: the Zurich public transport network drawn from its timetable.'
};

const escape = (text: string) => text.replaceAll('&', '&amp;').replaceAll('"', '&quot;');

/** The tags for the page at `path` besides its title, which the page sets itself, or nothing for a path that is not one. */
export function headTags(path: string): string {
	const page = PAGES.find((p) => p.path === path);
	if (!page) return '';
	const url = `${SITE_URL}${page.path}`;
	const [title, description] = [escape(page.title), escape(page.description)];
	return [
		`<meta name="description" content="${description}" />`,
		`<link rel="canonical" href="${url}" />`,
		`<meta property="og:type" content="website" />`,
		`<meta property="og:title" content="${title}" />`,
		`<meta property="og:description" content="${description}" />`,
		`<meta property="og:url" content="${url}" />`,
		`<meta property="og:image" content="${IMAGE.url}" />`,
		`<meta property="og:image:width" content="1200" />`,
		`<meta property="og:image:height" content="630" />`,
		`<meta property="og:image:alt" content="${IMAGE.alt}" />`,
		// X reads the title, description and image from the tags above.
		`<meta name="twitter:card" content="summary_large_image" />`
	].join('\n');
}
