/**
 * Light or dark: the visitor's choice if they made one, else the system's.
 * `app.html` sets `data-theme` before first paint; this changes it afterwards.
 */
export type Theme = 'light' | 'dark';

const KEY = 'theme';

function apply(theme: Theme): void {
	document.documentElement.dataset.theme = theme;
}

export function toggleTheme(): void {
	const next: Theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
	apply(next);
	try {
		localStorage.setItem(KEY, next);
	} catch {
		// Storage can be blocked; the choice then lasts for this visit.
	}
}

/** Follows the system setting while the visitor has not chosen. */
export function followSystemTheme(): () => void {
	const query = window.matchMedia('(prefers-color-scheme: dark)');
	const update = () => {
		let chosen = false;
		try {
			chosen = localStorage.getItem(KEY) !== null;
		} catch {
			// Blocked storage: nothing was saved, so keep following.
		}
		if (!chosen) apply(query.matches ? 'dark' : 'light');
	};
	query.addEventListener('change', update);
	return () => query.removeEventListener('change', update);
}
