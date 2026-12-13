/** What search engines and link previews are told about each page. */
export const SITE_URL = 'https://transit.agarwal.systems';

export interface Page {
	path: string;
	title: string;
	description: string;
	/** Drawn only in the browser, so its HTML arrives without a title of its own. */
	shell: boolean;
}

export const PAGES: Page[] = [
	{
		path: '/',
		title: 'Transit Intelligence',
		description:
			'Zurich public transport as a weighted network: explore the timetable, its weak points and how one delay spreads.',
		shell: false
	},
	{
		path: '/network',
		title: 'Network — Transit Intelligence',
		description:
			'Map of Zurich’s public transport network from the timetable: trips by mode, time of day and weekday, and what changed between two dates.',
		shell: true
	},
	{
		path: '/analysis',
		title: 'Analysis — Transit Intelligence',
		description:
			'Which stations and links in Zurich’s public transport network are single points of failure, and what closing them does to journeys.',
		shell: true
	},
	{
		path: '/delays',
		title: 'Delays — Transit Intelligence',
		description:
			'Hold one tram or bus on Zurich’s timetable and watch the delay spread to other trips. A simulation, not live data.',
		shell: true
	}
];

const escape = (text: string) => text.replaceAll('&', '&amp;').replaceAll('"', '&quot;');

/** The tags for the page at `path`, or nothing for a path that is not one. */
export function headTags(path: string): string {
	const page = PAGES.find((p) => p.path === path);
	if (!page) return '';
	const url = `${SITE_URL}${page.path}`;
	const [title, description] = [escape(page.title), escape(page.description)];
	return [
		...(page.shell ? [`<title>${title}</title>`] : []),
		`<meta name="description" content="${description}" />`,
		`<link rel="canonical" href="${url}" />`,
		`<meta property="og:type" content="website" />`,
		`<meta property="og:title" content="${title}" />`,
		`<meta property="og:description" content="${description}" />`,
		`<meta property="og:url" content="${url}" />`
	].join('\n');
}
