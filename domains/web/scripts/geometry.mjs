/** Geometry helpers for building the context layer. Points are [lon, lat]. */

const key = ([lon, lat]) => `${lon},${lat}`;

/**
 * Join lines that share end points into longer chains, in either direction.
 * A chain that returns to its start is a closed ring.
 */
export function stitch(lines) {
	const ends = new Map();
	lines.forEach((line, i) => {
		for (const end of [line[0], line.at(-1)]) {
			ends.set(key(end), [...(ends.get(key(end)) ?? []), i]);
		}
	});
	const used = new Set();
	const chains = [];
	lines.forEach((line, i) => {
		if (used.has(i)) return;
		used.add(i);
		let chain = [...line];
		// Grow from the tail, then turn round and grow from the other end.
		for (let turn = 0; turn < 2; turn++) {
			while (key(chain[0]) !== key(chain.at(-1))) {
				const tail = key(chain.at(-1));
				const next = ends.get(tail).find((j) => !used.has(j));
				if (next === undefined) break;
				used.add(next);
				const piece = key(lines[next][0]) === tail ? lines[next] : [...lines[next]].reverse();
				chain.push(...piece.slice(1));
			}
			chain.reverse();
		}
		chains.push(chain);
	});
	return chains;
}

export function isRing(chain) {
	return chain.length >= 4 && key(chain[0]) === key(chain.at(-1));
}

/** Douglas–Peucker with a tolerance in metres. The two end points are kept. */
export function simplify(points, tolerance) {
	if (points.length < 3) return points;
	const east = 111320 * Math.cos((points[0][1] * Math.PI) / 180);
	const xy = points.map(([lon, lat]) => [lon * east, lat * 110540]);
	const keep = new Set([0, points.length - 1]);
	const spans = [[0, points.length - 1]];
	while (spans.length) {
		const [from, to] = spans.pop();
		const [ax, ay] = xy[from];
		const dx = xy[to][0] - ax;
		const dy = xy[to][1] - ay;
		const length = dx * dx + dy * dy;
		let worst = 0;
		let at = 0;
		for (let i = from + 1; i < to; i++) {
			const [px, py] = xy[i];
			// Distance to the segment; to the start point when the span closes on itself.
			const t = length ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / length)) : 0;
			const distance = Math.hypot(px - ax - t * dx, py - ay - t * dy);
			if (distance > worst) [worst, at] = [distance, i];
		}
		if (worst > tolerance) {
			keep.add(at);
			spans.push([from, at], [at, to]);
		}
	}
	return points.filter((_, i) => keep.has(i));
}

/** Whether a point is inside a closed ring (even–odd rule). */
export function inRing([x, y], ring) {
	let inside = false;
	for (let i = 1; i < ring.length; i++) {
		const [ax, ay] = ring[i - 1];
		const [bx, by] = ring[i];
		if (ay > y !== by > y && x < ax + ((y - ay) * (bx - ax)) / (by - ay)) inside = !inside;
	}
	return inside;
}
