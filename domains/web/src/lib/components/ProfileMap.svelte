<script lang="ts">
	// One measure over the region's stations, by circle size; the five highest named.
	import type { FeatureCollection, Position } from 'geojson';

	import { fit, path } from '../delays/project.ts';

	let {
		title,
		note,
		places,
		lines,
		context
	}: {
		title: string;
		note: string;
		/** The highest first. */
		places: { name: string; lon: number; lat: number; value: number }[];
		lines: [number, number][][];
		context: FeatureCollection | undefined;
	} = $props();

	const WIDTH = 480;
	const HEIGHT = 640;

	const view = $derived(
		fit(
			places.slice(0, 30).map((p) => [p.lon, p.lat]),
			WIDTH,
			HEIGHT,
			40
		)
	);
	const at = (p: Position) => p as [number, number];
	const water = $derived(
		(context?.features ?? []).map((f) => {
			const lake = f.geometry.type === 'MultiPolygon';
			const parts =
				f.geometry.type === 'MultiPolygon'
					? f.geometry.coordinates.flat()
					: f.geometry.type === 'MultiLineString'
						? f.geometry.coordinates
						: [];
			return {
				kind: String(f.properties?.kind),
				d: parts.map((ring) => path(view, ring.map(at), lake)).join('')
			};
		})
	);
	const network = $derived(lines.map((l) => path(view, l)).join(''));
	const top = $derived(Math.max(places[0]?.value ?? 0, Number.EPSILON));
	const circles = $derived(
		places.slice(0, 120).map((p) => {
			const [x, y] = view(p.lon, p.lat);
			return { name: p.name, x, y, r: 2 + 14 * Math.sqrt(p.value / top) };
		})
	);
	// A name that would sit on a higher one goes to the other side, or nowhere.
	const names = $derived.by(() => {
		const taken: [number, number, number, number][] = [];
		return circles.slice(0, 5).flatMap((c, i) => {
			const text = `${i + 1} ${c.name}`;
			const wide = 6.6 * text.length;
			for (const side of [1, -1]) {
				const left = side > 0 ? c.x + c.r + 5 : c.x - c.r - 5 - wide;
				const box: [number, number, number, number] = [left, c.y - 8, left + wide, c.y + 8];
				const free = !taken.some(
					(b) => box[0] < b[2] && b[0] < box[2] && box[1] < b[3] && b[1] < box[3]
				);
				if (free && box[0] > 4 && box[2] < WIDTH - 4) {
					taken.push(box);
					return [
						{ text, x: c.x + side * (c.r + 5), y: c.y + 4, anchor: side > 0 ? 'start' : 'end' }
					];
				}
			}
			return [];
		});
	});
</script>

<figure>
	<figcaption>
		<strong>{title}</strong>
		<span>{note}</span>
	</figcaption>
	<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{title}. {note}">
		{#each water as shape (shape.kind)}
			<path class={shape.kind} d={shape.d} />
		{/each}
		<path class="network" d={network} />
		{#each circles as c (c.name + c.x)}
			<circle cx={c.x} cy={c.y} r={c.r} />
		{/each}
		{#each names as name (name.text)}
			<text x={name.x} y={name.y} text-anchor={name.anchor}>{name.text}</text>
		{/each}
	</svg>
</figure>

<style>
	figure {
		flex: 1 1 320px;
		min-width: 0;
		margin: 0;
	}
	figcaption {
		display: grid;
		padding: 12px 16px;
		border-bottom: 1px solid var(--hair);
	}
	figcaption strong {
		font-size: 15px;
		font-weight: 600;
	}
	figcaption span {
		font-size: 12px;
		color: var(--ink2);
	}
	svg {
		display: block;
		width: 100%;
	}
	path {
		fill: none;
	}
	.lake {
		fill: var(--lake);
		stroke: var(--shore);
	}
	.river {
		stroke: var(--shore);
		stroke-width: 2;
	}
	.border,
	.city {
		stroke: var(--mid);
		stroke-dasharray: 1 3;
	}
	.network {
		stroke: var(--w1);
		stroke-opacity: 0.6;
	}
	circle {
		fill: var(--accent);
		fill-opacity: 0.22;
		stroke: var(--accent);
		stroke-width: 1.6;
	}
	text {
		font-size: 12px;
		font-weight: 600;
		fill: var(--ink);
		stroke: var(--paper);
		stroke-width: 4;
		paint-order: stroke;
	}
</style>
