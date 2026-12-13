<script lang="ts">
	// Stations cut off against how central each station is. The many that cut off
	// nothing are ticks on the baseline; the ranked list beside it is the table.
	interface Point {
		key: number;
		name: string;
		rank: number;
		cut: number;
	}
	let { points, onPick }: { points: Point[]; onPick: (key: number) => void } = $props();

	const width = 432;
	const height = 190;
	const margin = { left: 26, right: 6, top: 14, bottom: 28 };

	const most = $derived(Math.max(1, ...points.map((p) => p.cut)));
	const last = $derived(Math.max(2, ...points.map((p) => p.rank)));
	const x = (rank: number) =>
		margin.left + ((width - margin.left - margin.right) * (rank - 1)) / (last - 1);
	const y = (cut: number) => margin.top + (height - margin.top - margin.bottom) * (1 - cut / most);
	const step = $derived(Math.max(1, Math.ceil(most / 3)));
	const ticks = $derived(Array.from({ length: Math.floor(most / step) + 1 }, (_, i) => i * step));

	const cutting = $derived(points.filter((p) => p.cut > 0));
	// Named: the worst, and the most central one that cuts anything off.
	const named = $derived.by(() => {
		const worst = [...cutting].sort((a, b) => b.cut - a.cut || a.rank - b.rank)[0];
		const central = [...cutting].sort((a, b) => a.rank - b.rank)[0];
		return [...new Set([worst, central])].filter((p) => p !== undefined);
	});
</script>

<svg
	{width}
	{height}
	viewBox="0 0 {width} {height}"
	role="img"
	aria-label="Stations cut off against betweenness rank"
>
	{#each ticks as tick (tick)}
		<path class="grid" d="M{margin.left} {y(tick)}H{width - margin.right}" />
		<text x={margin.left - 6} y={y(tick) + 4} text-anchor="end">{tick}</text>
	{/each}
	{#each points as point (point.key)}
		{#if point.cut === 0}
			<path class="none" d="M{x(point.rank)} {y(0) - 2}v4" />
		{/if}
	{/each}
	{#each cutting as point (point.key)}
		<!-- The list offers the same choice to the keyboard. -->
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
		<circle cx={x(point.rank)} cy={y(point.cut)} r="4" onclick={() => onPick(point.key)}>
			<title>{point.name}: cuts off {point.cut}, betweenness rank {point.rank}</title>
		</circle>
	{/each}
	{#each named as point, i (point.key)}
		{@const right = x(point.rank) > width / 2}
		<text
			class="name"
			x={x(point.rank) + (right ? -8 : 8)}
			y={Math.max(11, y(point.cut) + (i === 0 ? 4 : -9))}
			text-anchor={right ? 'end' : 'start'}
		>
			{point.name}
		</text>
	{/each}
	<text x={margin.left} y={height - 6}>most central</text>
	<text x={(width + margin.left) / 2} y={height - 6} text-anchor="middle">betweenness rank →</text>
	<text x={width - margin.right} y={height - 6} text-anchor="end">least central</text>
</svg>

<style>
	svg {
		display: block;
		max-width: 100%;
		height: auto;
	}
	text {
		fill: var(--ink3);
		font-size: 11px;
	}
	.name {
		fill: var(--ink);
		font-weight: 500;
		paint-order: stroke;
		stroke: var(--paper);
		stroke-width: 3px;
	}
	.grid {
		stroke: var(--hair);
	}
	.none {
		stroke: var(--mid);
		stroke-width: 0.6px;
	}
	circle {
		fill: var(--ink);
		stroke: var(--paper);
		stroke-width: 1.5px;
		cursor: pointer;
	}
</style>
