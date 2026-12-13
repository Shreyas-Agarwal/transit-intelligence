/** A plain Web Mercator fit, for the small maps drawn as SVG. */

export interface View {
	(lon: number, lat: number): [number, number];
	/** Whether a drawn point is in or near the frame. */
	near(point: [number, number]): boolean;
}

const mercator = (lat: number) =>
	(Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * 180) / Math.PI;

/** Fits `points`, as `[lon, lat]`, into a `width` by `height` frame. */
export function fit(
	points: [number, number][],
	width: number,
	height: number,
	padding: number,
	minSpan = 0.02
): View {
	const xs = points.map(([lon]) => lon);
	const ys = points.map(([, lat]) => mercator(lat));
	const bounds = (values: number[]) =>
		values.length ? [Math.min(...values), Math.max(...values)] : [0, 0];
	const [[left, right], [bottom, top]] = [bounds(xs), bounds(ys)];
	const scale = Math.min(
		(width - 2 * padding) / Math.max(right! - left!, minSpan),
		(height - 2 * padding) / Math.max(top! - bottom!, minSpan)
	);
	const [cx, cy] = [(left! + right!) / 2, (bottom! + top!) / 2];
	const view = ((lon: number, lat: number) => [
		(lon - cx) * scale + width / 2,
		(cy - mercator(lat)) * scale + height / 2
	]) as View;
	view.near = ([x, y]) => x > -60 && x < width + 60 && y > -60 && y < height + 60;
	return view;
}

/** An SVG path through the points; empty if none of it would show. */
export function path(view: View, points: [number, number][], closed = false): string {
	const drawn = points.map(([lon, lat]) => view(lon, lat));
	if (drawn.length < 2 || (!closed && !drawn.some((p) => view.near(p)))) return '';
	const d = drawn.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L');
	return `M${d}${closed ? 'Z' : ''}`;
}
