<script lang="ts">
	import { onMount } from 'svelte';

	import { city, ensureCity, switchCity } from '#lib/city.svelte.ts';
	import { isPublished } from '#lib/data/api.ts';
	import { toggleTheme } from '#lib/theme.ts';

	// `compact` is the map pages' bar: the full width, and lower, to leave the map room.
	let {
		compact = false,
		current
	}: { compact?: boolean; current?: 'network' | 'analysis' | 'delays' | 'access' } = $props();
	// A failure shows on the page's own data; the selector then simply stays out.
	onMount(() => void ensureCity().catch(() => {}));
</script>

<header class:compact>
	<div class="bar">
		<a href="/" class="brand">
			<svg width="30" height="14" viewBox="0 0 30 14" aria-hidden="true">
				<circle
					cx="6.5"
					cy="7"
					r="4.75"
					fill="var(--paper)"
					stroke="var(--ink)"
					stroke-width="1.6"
				/><path d="M11.5 7H19" stroke="var(--ink)" stroke-width="1.6" /><circle
					cx="23.5"
					cy="7"
					r="5.5"
					fill="var(--accent)"
				/>
			</svg>
			<span class="name">Transit Intelligence</span>
			{#if compact && city.name && current !== 'access'}<span class="caps">{city.name}</span>{/if}
		</a>
		<nav>
			<a class="lnk" href="/network" aria-current={current === 'network' ? 'page' : undefined}>
				Network
			</a>
			{#if city.analysis}
				<a class="lnk" href="/analysis" aria-current={current === 'analysis' ? 'page' : undefined}>
					Analysis
				</a>
			{/if}
			<!-- Its data comes from the API; the published site does not carry it yet. -->
			{#if !isPublished()}
				<a class="lnk" href="/access" aria-current={current === 'access' ? 'page' : undefined}>
					Access
				</a>
			{/if}
			{#if city.delays}
				<a class="lnk" href="/delays" aria-current={current === 'delays' ? 'page' : undefined}>
					Delays
				</a>
			{/if}
		</nav>
		<div class="side">
			{#if city.cities.length > 1 && current !== 'access'}
				<select
					class="city"
					aria-label="City"
					value={city.id}
					onchange={(event) => switchCity(event.currentTarget.value)}
				>
					{#each city.cities as option (option.id)}
						<option value={option.id}>{option.name}</option>
					{/each}
				</select>
			{/if}
			<a class="lnk" href="https://agarwal.systems">agarwal.systems ↗</a>
			<button type="button" class="theme btn-l" onclick={toggleTheme}>
				<span class="when-light">Dark mode</span>
				<span class="when-dark">Light mode</span>
			</button>
		</div>
	</div>
</header>

<style>
	header {
		border-bottom: 1px solid var(--ink);
	}
	.bar {
		max-width: 1328px;
		min-height: 72px;
		margin: 0 auto;
		padding: 14px clamp(20px, 4vw, 56px);
		box-sizing: border-box;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 16px 32px;
	}
	.brand {
		display: flex;
		align-items: center;
		gap: 14px;
	}
	.name {
		font-size: 18px;
		font-weight: 600;
		letter-spacing: -0.02em;
	}
	nav {
		display: flex;
		flex-wrap: wrap;
		gap: 12px 32px;
		font-size: 15px;
		font-weight: 500;
	}
	nav a {
		padding: 4px 0;
		border-bottom: 2px solid transparent;
	}
	nav a[aria-current='page'] {
		border-bottom-color: var(--ink);
	}
	.side {
		display: flex;
		align-items: center;
		gap: 20px;
		font-size: 15px;
		font-weight: 500;
	}
	.compact .bar {
		max-width: none;
		min-height: 55px;
		padding: 8px 24px;
		gap: 10px 28px;
	}
	.compact .brand {
		gap: 12px;
	}
	.compact .name {
		font-size: 17px;
	}
	.compact .caps {
		margin-left: 8px;
		font-size: 12px;
	}
	.compact nav,
	.compact .side {
		font-size: 14px;
	}
	.compact nav {
		column-gap: 28px;
	}
	.city {
		min-height: 32px;
		padding: 0 8px;
		border: 1px solid var(--ink);
		background: var(--paper);
		color: var(--ink);
		font:
			500 13px 'Inter Tight',
			system-ui,
			sans-serif;
		cursor: pointer;
	}
	.theme {
		min-height: 32px;
		padding: 0 12px;
		border: 1px solid var(--ink);
		background: transparent;
		color: var(--ink);
		font:
			500 13px 'Inter Tight',
			system-ui,
			sans-serif;
		cursor: pointer;
	}
</style>
