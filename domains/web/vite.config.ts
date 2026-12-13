import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { createLogger, defineConfig } from 'vite';

// DuckDB's package ships source maps that point outside itself, so the dev server
// warns once per source file, well over a hundred lines. Drop that message only.
const logger = createLogger();
const warnOnce = logger.warnOnce.bind(logger);
logger.warnOnce = (message, options) => {
	const noise =
		message.includes('points to a source file outside its package') && message.includes('@duckdb');
	if (!noise) warnOnce(message, options);
};

export default defineConfig({
	customLogger: logger,
	// PUBLIC_DATA_MODE picks where Compare and Run read from (ADR 0020).
	envPrefix: ['VITE_', 'PUBLIC_'],
	// The API (domains/api) is served from the same origin as the site.
	server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
	plugins: [sveltekit({ adapter: adapter() })]
});
