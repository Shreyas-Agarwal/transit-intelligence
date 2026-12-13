<script lang="ts">
	import { onMount } from 'svelte';

	import ComparePanel from '#lib/components/ComparePanel.svelte';
	import Header from '#lib/components/Header.svelte';
	import RunPanel from '#lib/components/RunPanel.svelte';
	import {
		BAND_HOURS,
		BAND_LABELS,
		BANDS,
		DEFAULT_FILTERS,
		WEEKDAYS,
		type Filters
	} from '#lib/data/filters.ts';
	import type { Diff } from '#lib/data/comparison.ts';
	import { formatDate } from '#lib/data/dates.ts';
	import { loadNetwork, type Network } from '#lib/data/network.ts';
	import { NetworkMap, type Hover } from '#lib/map/NetworkMap.ts';
	import { buildDots, buildLines, CLASS_BREAKS, MODES, modeSlot } from '#lib/map/weights.ts';

	let container: HTMLDivElement;
	let filters: Filters = $state({ ...DEFAULT_FILTERS });
	let network: Network | undefined = $state.raw();
	let map: NetworkMap | undefined = $state.raw();
	let byMode = $state(false);
	const VIEWS = [
		{ id: 'network', label: 'Network' },
		{ id: 'compare', label: 'Compare' },
		{ id: 'run', label: 'Run' }
	] as const;
	let view = $state<(typeof VIEWS)[number]['id']>('network');
	const comparing = $derived(view === 'compare');
	let hover: Hover = $state.raw(null);
	let shown = $state({ stations: 0, links: 0 });
	let error = $state('');

	// The colours describe whole lines, or one line's links once it is picked.
	const LINE_LABELS = {
		added: 'Added line',
		removed: 'Removed line',
		changed: 'Changed line',
		same: 'Other links'
	} as const;
	const LINK_LABELS = {
		added: 'Gained by this line',
		removed: 'Dropped by this line',
		changed: 'Kept',
		same: 'Other links'
	} as const;
	let picked = $state(false);
	const segmentLabels = $derived(picked ? LINK_LABELS : LINE_LABELS);

	const names = $derived(new Map(network?.stations.map((s) => [s.key, s.name])));
	const rate = (n: number) => (n < 10 ? n.toFixed(1) : Math.round(n).toString());

	onMount(() => {
		// `/network?view=compare` and `?view=run` open those views.
		const wanted = new URLSearchParams(location.search).get('view');
		view = VIEWS.find((v) => v.id === wanted)?.id ?? 'network';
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

	const draw = (diff: Diff | null) => {
		hover = null;
		picked = diff?.picked ?? false;
		void map?.showDiff(diff);
	};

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
			<div class="plate views" role="group" aria-label="View">
				{#each VIEWS as option (option.id)}
					<button
						type="button"
						aria-pressed={view === option.id}
						onclick={() => {
							view = option.id;
							hover = null;
						}}
					>
						{option.label}
					</button>
				{/each}
			</div>
			{#if view === 'network'}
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
			{/if}
		</form>

		{#if comparing && map}
			<ComparePanel onDraw={draw} />
		{:else if view === 'run' && map}
			<RunPanel {map} />
		{/if}

		{#if error}
			<div class="plate notice" role="alert">
				<strong>The network could not be shown.</strong>
				<span>{error}</span>
			</div>
		{:else if !network}
			<div class="plate notice" role="status">Loading the network…</div>
		{/if}

		<div class="bottom" class:beside={comparing} hidden={view === 'run'}>
			{#if hover}
				<div class="plate card">
					{#if hover.kind === 'change'}
						<strong>{hover.segment.names[0]} – {hover.segment.names[1]}</strong>
						<span>
							{segmentLabels[hover.segment.state]}
							{hover.segment.lines.length ? `: ${hover.segment.lines.join(', ')}` : ''}
						</span>
						{#if hover.segment.state === 'removed'}
							<span>
								{hover.segment.served
									? 'Other lines still run here regularly.'
									: 'No line runs here regularly any more.'}
							</span>
						{/if}
					{:else if hover.kind === 'station'}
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
				{#if comparing}
					{#each Object.entries(segmentLabels) as [state, label] (state)}
						<span class="key">
							<svg width="22" height="10" aria-hidden="true">
								<path
									d="M1 5H21"
									style="stroke: var(--{state === 'same'
										? 'w1'
										: `diff-${state}`}); stroke-width: {state === 'same'
										? 1
										: 3}; stroke-dasharray: {state === 'removed' ? '5 3' : 'none'}"
								/>
							</svg>
							{label}
						</span>
					{/each}
				{:else}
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
							· snapshot {formatDate(network.meta.snapshot)}
						</span>
					{/if}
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
				<a class="lnk credit" href="https://opentransportdata.swiss">
					Timetable data: opentransportdata.swiss
				</a>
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
	.bottom[hidden] {
		display: none;
	}
	.views {
		display: flex;
		gap: 4px;
		padding: 4px;
		pointer-events: auto;
	}
	.views button {
		border: 0;
		padding: 0 10px;
		min-height: 28px;
		background: transparent;
		color: var(--ink);
		font:
			500 14px 'Inter Tight',
			system-ui,
			sans-serif;
		cursor: pointer;
	}
	.views button[aria-pressed='true'] {
		background: var(--ink);
		color: var(--on-ink);
	}
	/* Clear of the comparison panel; below it on a narrow screen the legend is hidden. */
	.beside {
		left: 422px;
	}
	@media (max-width: 800px) {
		.beside {
			display: none;
		}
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
