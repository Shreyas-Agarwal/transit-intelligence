<script lang="ts">
	import { onMount } from 'svelte';

	import Header from '#lib/components/Header.svelte';
	import {
		BAND_HOURS,
		BAND_LABELS,
		BANDS,
		DEFAULT_FILTERS,
		WEEKDAYS,
		type Filters
	} from '#lib/data/filters.ts';
	import { loadNetwork, type Network } from '#lib/data/network.ts';
	import { NetworkMap, type Hover } from '#lib/map/NetworkMap.ts';
	import { buildDots, buildLines, CLASS_BREAKS, MODES, modeSlot } from '#lib/map/weights.ts';

	let container: HTMLDivElement;
	let filters: Filters = $state({ ...DEFAULT_FILTERS });
	let network: Network | undefined = $state.raw();
	let map: NetworkMap | undefined = $state.raw();
	let byMode = $state(false);
	let hover: Hover = $state.raw(null);
	let shown = $state({ stations: 0, links: 0 });
	let error = $state('');

	const names = $derived(new Map(network?.stations.map((s) => [s.key, s.name])));
	const rate = (n: number) => (n < 10 ? n.toFixed(1) : Math.round(n).toString());

	onMount(() => {
		let gone = false;
		loadNetwork()
			.then((loaded) => {
				if (gone) return loaded.close();
				map = new NetworkMap(container, loaded.meta.region, (h) => (hover = h));
				network = loaded;
			})
			.catch((e: unknown) => (error = e instanceof Error ? e.message : String(e)));
		return () => {
			gone = true;
			map?.destroy();
			void network?.close();
		};
	});

	$effect(() => map?.setByMode(byMode));

	const modeKeys = $derived.by(() => {
		const present = new Set((network?.modes ?? []).map(modeSlot));
		return [...MODES, 'other' as const].filter(
			(slot) => present.has(slot) && (filters.mode === 'all' || modeSlot(filters.mode) === slot)
		);
	});

	// Redraw on every filter change; a slower, older query must not overwrite a newer one.
	let latest = 0;
	$effect(() => {
		const current = network;
		if (!current) return;
		const wanted = { ...filters };
		const ticket = ++latest;
		current
			.trips(wanted)
			.then((trips) => {
				if (ticket !== latest) return;
				const lines = buildLines(current.edges, trips, BAND_HOURS[wanted.band]);
				const dots = buildDots(current.stations, lines);
				hover = null;
				shown = { stations: dots.length, links: lines.length };
				return map?.show(lines, dots);
			})
			.catch((e: unknown) => (error = e instanceof Error ? e.message : String(e)));
	});
</script>

<svelte:head><title>Network — Transit Intelligence</title></svelte:head>

<div class="page">
	<Header />
	<main>
		<div class="map" bind:this={container}></div>

		<form class="filters" aria-label="Map filters">
			<label class="plate">
				<span class="caps">Mode</span>
				<select bind:value={filters.mode}>
					<option value="all">All</option>
					{#each network?.modes ?? [] as mode (mode)}
						<option value={mode}>{mode[0]?.toUpperCase()}{mode.slice(1)}</option>
					{/each}
				</select>
			</label>
			<label class="plate">
				<span class="caps">Band</span>
				<select bind:value={filters.band}>
					{#each ['all', ...BANDS] as const as band (band)}
						<option value={band}>{BAND_LABELS[band]}</option>
					{/each}
				</select>
			</label>
			<label class="plate">
				<span class="caps">Weekday</span>
				<select bind:value={filters.weekday}>
					{#each WEEKDAYS as day (day.value)}
						<option value={day.value}>{day.label}</option>
					{/each}
				</select>
			</label>
			<label class="plate">
				<input type="checkbox" bind:checked={byMode} />
				<span>Colour by mode</span>
			</label>
		</form>

		{#if error}
			<div class="plate notice" role="alert">
				<strong>The network could not be shown.</strong>
				<span>{error}</span>
			</div>
		{:else if !network}
			<div class="plate notice" role="status">Loading the network…</div>
		{/if}

		<div class="bottom">
			{#if hover}
				<div class="plate card">
					{#if hover.kind === 'station'}
						<strong>{hover.station.name}</strong>
						<span>{rate(hover.station.departures)} departures per hour</span>
					{:else}
						<strong>{names.get(hover.line.source)} – {names.get(hover.line.target)}</strong>
						<span>{hover.line.mode}</span>
						{#if hover.line.forward > 0}
							<span>→ {names.get(hover.line.target)}: {rate(hover.line.forward)} per hour</span>
						{/if}
						{#if hover.line.backward > 0}
							<span>→ {names.get(hover.line.source)}: {rate(hover.line.backward)} per hour</span>
						{/if}
					{/if}
				</div>
			{/if}
			<div class="plate legend">
				{#if byMode}
					<span class="caps">Mode</span>
					{#each modeKeys as slot (slot)}
						<span class="key">
							<svg width="22" height="10" aria-hidden="true">
								<path d="M1 5H21" style="stroke: var(--m-{slot}); stroke-width: 3" />
							</svg>
							{slot[0]?.toUpperCase()}{slot.slice(1)}
						</span>
					{/each}
					<span class="break"></span>
				{/if}
				<span class="caps">Trips per hour, busier direction</span>
				{#each [`under ${CLASS_BREAKS[0]}`, `${CLASS_BREAKS[0]}–${CLASS_BREAKS[1]}`, `${CLASS_BREAKS[1]}–${CLASS_BREAKS[2]}`, `${CLASS_BREAKS[2]} and more`] as label, i (label)}
					<span class="key">
						<svg width="22" height="10" aria-hidden="true">
							<path d="M1 5H21" style="stroke: var(--w{i}); stroke-width: var(--sw{i})" />
						</svg>
						{label}
					</span>
				{/each}
				{#if network}
					<span class="count" aria-live="polite">
						{shown.stations.toLocaleString('en')} stations · {shown.links.toLocaleString('en')} links
						· snapshot {network.meta.snapshot.slice(-8)}
					</span>
				{/if}
				<span class="key">
					<svg width="22" height="10" aria-hidden="true">
						<path
							d="M1 5H21"
							style="stroke: var(--mid); stroke-width: 1.2; stroke-dasharray: 6 4"
						/>
					</svg>
					Country border
				</span>
				<a class="lnk credit" href="https://www.openstreetmap.org/copyright">
					Water and borders © OpenStreetMap contributors
				</a>
			</div>
		</div>
	</main>
</div>

<style>
	.page {
		display: flex;
		flex-direction: column;
		height: 100dvh;
	}
	main {
		position: relative;
		flex: 1;
		min-height: 420px;
	}
	.map {
		position: absolute;
		inset: 0;
		background: var(--paper);
	}
	.plate {
		background: var(--plate);
		border: 1px solid var(--ink);
		padding: 8px 12px;
		font-size: 14px;
	}
	.caps {
		font-size: 12px;
		letter-spacing: 0.12em;
		text-transform: uppercase;
		font-weight: 500;
		color: var(--ink3);
	}
	.filters {
		position: absolute;
		top: 16px;
		left: 16px;
		right: 16px;
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		pointer-events: none;
	}
	.filters label {
		display: flex;
		align-items: center;
		gap: 10px;
		pointer-events: auto;
	}
	select {
		border: 0;
		background: var(--plate);
		color: var(--ink);
		font:
			500 14px 'Inter Tight',
			system-ui,
			sans-serif;
		min-height: 28px;
		cursor: pointer;
	}
	.notice {
		position: absolute;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		display: grid;
		gap: 4px;
		max-width: min(420px, 80vw);
	}
	.bottom {
		position: absolute;
		left: 16px;
		right: 72px;
		bottom: 16px;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 8px;
		pointer-events: none;
	}
	.card {
		display: grid;
		gap: 2px;
	}
	.legend {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px 18px;
	}
	.key {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.count {
		color: var(--ink3);
	}
	.credit {
		color: var(--ink3);
		pointer-events: auto;
	}
	.break {
		flex-basis: 100%;
	}
	input {
		accent-color: var(--ink);
		margin: 0;
		cursor: pointer;
	}
	:global(.station-label) {
		font-size: 12px;
		font-weight: 500;
		pointer-events: none;
		white-space: nowrap;
		/* A halo in the paper colour keeps names readable over lines. */
		text-shadow:
			0 0 3px var(--paper),
			0 0 3px var(--paper),
			0 0 3px var(--paper);
	}
	:global(.maplibregl-ctrl-group),
	:global(.maplibregl-ctrl-scale) {
		background: var(--plate);
		color: var(--ink);
		border-color: var(--ink);
		border-radius: 0;
	}
	:global([data-theme='dark'] .maplibregl-ctrl-icon) {
		filter: invert(1);
	}
</style>
