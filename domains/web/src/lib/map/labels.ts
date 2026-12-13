/** Which station names fit on screen. With no basemap, names are the only landmarks. */

export interface Candidate {
	name: string;
	x: number;
	y: number;
}

/**
 * Takes candidates in priority order and keeps each one that is on screen and
 * clear of those already kept. A label is wide and flat, so the clearance is too.
 */
export function placeLabels<T extends Candidate>(
	candidates: T[],
	width: number,
	height: number,
	limit = 30,
	// How much room a name takes.
	clear = { x: 140, y: 28 }
): T[] {
	const kept: T[] = [];
	for (const c of candidates) {
		if (kept.length >= limit) break;
		if (c.x < 0 || c.y < 0 || c.x > width || c.y > height) continue;
		if (kept.some((k) => Math.abs(k.x - c.x) < clear.x && Math.abs(k.y - c.y) < clear.y)) continue;
		kept.push(c);
	}
	return kept;
}
