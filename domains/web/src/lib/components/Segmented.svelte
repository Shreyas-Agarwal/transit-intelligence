<script lang="ts" generics="T extends string | number">
	// One choice among a few, all in view.
	let {
		label,
		options,
		value,
		onChange,
		height = 36
	}: {
		label: string;
		options: readonly { value: T; label: string }[];
		value: T;
		onChange: (value: T) => void;
		height?: number;
	} = $props();
</script>

<div class="segments" role="group" aria-label={label}>
	{#each options as option (option.value)}
		<button
			type="button"
			style:height="{height}px"
			aria-pressed={value === option.value}
			onclick={() => onChange(option.value)}
		>
			{option.label}
		</button>
	{/each}
</div>

<style>
	.segments {
		display: flex;
		border: 1px solid var(--ink);
	}
	button {
		flex: 1 1 auto;
		min-width: 0;
		padding: 0 6px;
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 13px;
		font-weight: 500;
		white-space: nowrap;
		cursor: pointer;
	}
	button + button {
		border-left: 1px solid var(--hair);
	}
	button[aria-pressed='true'] {
		background: var(--ink);
		color: var(--on-ink);
	}
</style>
