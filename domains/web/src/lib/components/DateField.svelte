<script lang="ts">
	import { formatDate, parseDate } from '#lib/data/dates.ts';

	// The browser's own date field follows its locale, which may put the month first.
	let {
		label,
		value,
		min,
		max,
		onChange
	}: {
		label: string;
		value: string;
		min?: string;
		max?: string;
		onChange: (date: string) => void;
	} = $props();

	let picker: HTMLInputElement;
	let invalid = $state(false);

	function typed(input: HTMLInputElement) {
		const date = parseDate(input.value);
		invalid = !date;
		if (!date) return;
		input.value = formatDate(date);
		onChange(date);
	}
</script>

<span class="field">
	<input
		type="text"
		inputmode="numeric"
		placeholder="dd/mm/yyyy"
		aria-label="{label} date, day/month/year"
		aria-invalid={invalid}
		value={formatDate(value)}
		onchange={(event) => typed(event.currentTarget)}
	/>
	<button type="button" aria-label="Pick the {label} date" onclick={() => picker.showPicker()}>
		▾
	</button>
	<!-- Only its calendar is used. -->
	<input
		class="picker"
		type="date"
		tabindex="-1"
		aria-hidden="true"
		bind:this={picker}
		{min}
		{max}
		{value}
		onchange={(event) => {
			if (!event.currentTarget.value) return;
			invalid = false;
			onChange(event.currentTarget.value);
		}}
	/>
</span>

<style>
	.field {
		position: relative;
		display: flex;
		height: 40px;
		box-sizing: border-box;
		border: 1px solid var(--ink);
	}
	input,
	button {
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 14px;
		font-weight: 500;
	}
	input[type='text'] {
		width: 100%;
		min-width: 0;
		padding: 0 0 0 12px;
	}
	/* A second cue besides the message the panel shows. */
	input[aria-invalid='true'] {
		text-decoration: underline wavy var(--accent);
	}
	button {
		padding: 0 12px;
		font-size: 10px;
		cursor: pointer;
	}
	.picker {
		position: absolute;
		left: 0;
		bottom: 0;
		width: 1px;
		height: 1px;
		padding: 0;
		opacity: 0;
		pointer-events: none;
	}
</style>
