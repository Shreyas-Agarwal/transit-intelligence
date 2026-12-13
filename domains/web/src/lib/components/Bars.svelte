<script lang="ts">
	// Plain bars with a label under each and, where given, the value over it.
	let {
		label,
		bars,
		width = 900,
		height = 250
	}: {
		label: string;
		bars: { key: string; value: number; top: string; strong: boolean }[];
		width?: number;
		height?: number;
	} = $props();

	const max = $derived(Math.max(...bars.map((b) => b.value), Number.EPSILON));
	const step = $derived(width / Math.max(1, bars.length));
	const tall = (value: number) => Math.max(((height - 38) * value) / max, 1);
</script>

<svg viewBox="0 0 {width} {height}" role="img" aria-label={label}>
	{#each bars as bar, i (bar.key)}
		{@const x = i * step + step * 0.18}
		{@const h = tall(bar.value)}
		<rect {x} y={height - 20 - h} width={step * 0.64} height={h} class:strong={bar.strong} />
		<text x={x + step * 0.32} y={height - 6} class="key">{bar.key}</text>
		{#if bar.top}
			<text x={x + step * 0.32} y={height - 26 - h} class="top">{bar.top}</text>
		{/if}
	{/each}
</svg>

<style>
	svg {
		display: block;
		width: 100%;
		margin-top: 10px;
	}
	rect {
		fill: var(--mid);
	}
	rect.strong {
		fill: var(--accent);
	}
	text {
		text-anchor: middle;
		fill: var(--ink);
	}
	.key {
		font-size: 11px;
		fill: var(--ink3);
	}
	.top {
		font-size: 12px;
		font-weight: 500;
	}
</style>
