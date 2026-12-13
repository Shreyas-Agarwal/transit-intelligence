<script lang="ts" generics="T extends string">
	// One count per time band, as bars with their numbers; the chosen band is solid.
	let {
		bars,
		value,
		onPick
	}: {
		bars: { value: T; label: string; count: number }[];
		value: T | string;
		onPick: (value: T) => void;
	} = $props();

	const most = $derived(Math.max(1, ...bars.map((b) => b.count)));
</script>

<div class="bars">
	{#each bars as bar (bar.value)}
		<button type="button" aria-pressed={bar.value === value} onclick={() => onPick(bar.value)}>
			<span class="count">{bar.count}</span>
			<span class="bar" style:height="{Math.round((52 * bar.count) / most)}px" aria-hidden="true"
			></span>
			<span class="label">{bar.label}</span>
		</button>
	{/each}
</div>

<style>
	.bars {
		display: flex;
		align-items: flex-end;
		gap: 2px;
	}
	button {
		flex: 1 1 0;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 4px;
		padding: 0;
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 13px;
		cursor: pointer;
	}
	.bar {
		width: 24px;
		border-radius: 4px 4px 0 0;
		background: var(--w1);
	}
	button[aria-pressed='true'] .bar {
		background: var(--ink);
	}
	button[aria-pressed='true'] .count {
		font-weight: 600;
	}
	.label {
		font-size: 11px;
		color: var(--ink3);
	}
</style>
