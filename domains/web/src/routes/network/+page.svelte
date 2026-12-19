<script lang="ts">
	import { onMount } from 'svelte';

	import ComparePanel from '#lib/components/ComparePanel.svelte';
	import DateField from '#lib/components/DateField.svelte';
	import Header from '#lib/components/Header.svelte';
	import PageIntro from '#lib/components/PageIntro.svelte';
	import RunPanel from '#lib/components/RunPanel.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { BAND_HOURS, DEFAULT_FILTERS, type Filters, type Weekday } from '#lib/data/filters.ts';
	import { isPublished } from '#lib/data/api.ts';
	import { loadTimetables, weekday, type Diff } from '#lib/data/comparison.ts';
	import { formatDate } from '#lib/data/dates.ts';
	import { ensureCity } from '#lib/city.svelte.ts';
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
	const DAYS: { value: Weekday; label: string }[] = [
		{ value: 'weekdays', label: 'Mon–Fri' },
		{ value: 6, label: 'Saturday' },
		{ value: 7, label: 'Sunday' }
	];
	let view = $state<(typeof VIEWS)[number]['id']>('network');
	let layers = $state({ water: true, border: true, labels: true });
	let hover: Hover = $state.raw(null);
	let shown = $state({ stations: 0, links: 0 });
	let error = $state('');
	// The days the timetables cover; a date is read live, which the published site cannot do.
	// Today, or the nearest day the timetables cover.
	const clamp = (day: string) => (day < range.min ? range.min : day > range.max ? range.max : day);
	const today = new Date().toLocaleDateString('en-CA');
	let range = $state({ min: '', max: '' });

	// What a link's style means: for whole lines, or one line's links once it is picked.
	const LINE_LABELS = {
		added: 'Added line',
		removed: 'Removed line',
		changed: 'Route changed',
		retimed: 'Times changed',
		same: 'Other links'
	} as const;
	const LINK_LABELS = {
		added: 'Gained by this line',
		removed: 'Dropped by this line',
		changed: 'Kept',
		retimed: 'Kept',
		same: 'Other links'
	} as const;
	let picked = $state(false);
	const segmentLabels = $derived(picked ? LINK_LABELS : LINE_LABELS);

	const names = $derived(new Map(network?.stations.map((s) => [s.key, s.name])));
	const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);
	const rate = (n: number) => (n < 10 ? n.toFixed(1) : Math.round(n).toString());

	onMount(() => {
		// `/network?view=compare` and `?view=run` open those views.
		const wanted = new URLSearchParams(location.search).get('view');
		view = VIEWS.find((v) => v.id === wanted)?.id ?? 'network';
		let gone = false;
		if (!isPublished()) {
			loadTimetables()
				.then((found) => {
					range = {
						min: found.map((t) => t.first_date).sort()[0] ?? '',
						max:
							found
								.map((t) => t.last_date)
								.sort()
								.at(-1) ?? ''
					};
				})
				.catch(() => {});
		}
		ensureCity()
			.then((chosen) => loadNetwork(chosen.id))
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
	$effect(() => void map?.setLayers({ ...layers }));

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

{#snippet line(stroke: string, width: number | string, dash = 'none', length = 36)}
	<svg width={length} height="12" aria-hidden="true">
		<path
			d="M0 6H{length}"
			style="stroke: {stroke}; stroke-width: {width}; stroke-dasharray: {dash}"
		/>
	</svg>
{/snippet}

{#snippet layerChecks()}
	<div class="checks">
		<label><input type="checkbox" bind:checked={layers.water} />Water</label>
		<label><input type="checkbox" bind:checked={layers.border} />Country border</label>
		<label><input type="checkbox" bind:checked={layers.labels} />Station labels</label>
		{#if view === 'network'}
			<label><input type="checkbox" bind:checked={byMode} />Colour by mode</label>
		{/if}
	</div>
{/snippet}

<div class="page">
	<Header compact current="network" />
	<main>
		<aside class="rail" aria-label="Map controls">
			<PageIntro path="/network" />
			<div class="views">
				<Segmented
					label="View"
					options={VIEWS.map((v) => ({ value: v.id, label: v.label }))}
					value={view}
					height={40}
					onChange={(next) => {
						view = next;
						hover = null;
					}}
				/>
			</div>

			<div class="body">
				{#if view === 'network'}
					<section class="sect">
						<div class="field-group">
							<span class="caps">Mode</span>
							<Segmented
								label="Mode"
								options={[
									{ value: 'all', label: 'All' },
									...(network?.modes ?? []).map((m) => ({ value: m, label: capital(m) }))
								]}
								value={filters.mode}
								onChange={(mode) => (filters.mode = mode)}
							/>
						</div>
						{#if filters.date}
							<div class="field-group">
								<span class="caps">Date</span>
								<div class="datepick">
									<DateField
										label="Network"
										value={filters.date}
										min={range.min}
										max={range.max}
										onChange={(date) => (filters.date = date)}
									/>
									<button type="button" class="btn-l" onclick={() => (filters.date = null)}>
										Typical day
									</button>
								</div>
								<p class="hint">{weekday(filters.date)}: the trips that ran, not an average.</p>
							</div>
						{:else}
							<div class="field-group">
								<span class="caps">Weekday</span>
								<Segmented
									label="Weekday"
									options={DAYS}
									value={filters.weekday}
									onChange={(day) => (filters.weekday = day)}
								/>
							</div>
							{#if range.min}
								<button type="button" class="btn-l" onclick={() => (filters.date = clamp(today))}>
									Pick a date
								</button>
							{/if}
						{/if}
					</section>
					<section class="sect">
						<span class="caps">Layers</span>
						{@render layerChecks()}
					</section>
					<section class="sect">
						<span class="caps">Trips per hour, busier direction</span>
						<div class="keys">
							{#each [`${CLASS_BREAKS[2]} and more`, `${CLASS_BREAKS[1]}–${CLASS_BREAKS[2]}`, `${CLASS_BREAKS[0]}–${CLASS_BREAKS[1]}`, `under ${CLASS_BREAKS[0]}`] as label, i (label)}
								<span class="key">
									{@render line(`var(--w${3 - i})`, `var(--sw${3 - i})`)}{label}
								</span>
							{/each}
						</div>
						<div class="keys">
							<span class="key">
								<svg width="36" height="12" aria-hidden="true">
									<path d="M0 6H36" style="stroke: var(--w1); stroke-width: 2" />
									<path
										d="M16 2l5 4-5 4"
										style="stroke: var(--ink); fill: none; stroke-width: 1.8"
										stroke-linecap="round"
										stroke-linejoin="round"
									/>
								</svg>
								One way, or busier one way (zoom in)
							</span>
						</div>
						{#if byMode}
							<div class="keys">
								{#each modeKeys as slot (slot)}
									<span class="key">{@render line(`var(--m-${slot})`, 3)}{capital(slot)}</span>
								{/each}
							</div>
						{/if}
					</section>
				{:else}
					{#if view === 'compare' && map}
						<ComparePanel onDraw={draw} />
					{:else if view === 'run' && map}
						<RunPanel {map} />
					{/if}
					<details class="sect">
						<summary>
							<span>Layers</span>
							<span class="note">Water · Border · Labels</span>
						</summary>
						{@render layerChecks()}
					</details>
				{/if}
			</div>

			<footer>
				{#if network}
					{#if view === 'network'}
						<span aria-live="polite">
							{shown.stations.toLocaleString('en')} stations · {shown.links.toLocaleString('en')} links
						</span>
					{:else if view === 'run'}
						<span>Positions are interpolated from the published timetable.</span>
					{/if}
					<span>
						Snapshot {formatDate(network.meta.snapshot)} · Contract v{network.meta.contract_version}
					</span>
				{/if}
			</footer>
		</aside>

		<div class="stage">
			<div class="map" bind:this={container}></div>

			{#if error}
				<div class="plate notice" role="alert">
					<strong>The network could not be shown.</strong>
					<span>{error}</span>
				</div>
			{:else if !network}
				<div class="plate notice" role="status">Loading the network…</div>
			{/if}

			{#if hover && view !== 'run'}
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

			<p class="credit">
				<a class="lnk" href="https://www.openstreetmap.org/copyright">
					Water and borders © OpenStreetMap contributors
				</a>
				·
				<a class="lnk" href="https://opentransportdata.swiss">
					Timetable data opentransportdata.swiss
				</a>
			</p>
		</div>
	</main>
</div>

<style>
	.page {
		display: flex;
		flex-direction: column;
		height: 100dvh;
	}
	/* The run view's player is placed against this, across the rail and the map. */
	main {
		position: relative;
		display: flex;
		flex: 1;
		min-height: 480px;
	}
	.rail {
		display: flex;
		flex-direction: column;
		width: 380px;
		flex-shrink: 0;
		box-sizing: border-box;
		min-height: 0;
		border-right: 1px solid var(--ink);
	}
	.views {
		padding: 16px 20px;
	}
	.body {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-height: 0;
		overflow-y: auto;
	}
	.body > :global(*) {
		flex-shrink: 0;
	}
	footer {
		display: grid;
		padding: 14px 20px 16px;
		border-top: 1px solid var(--ink);
		font-size: 12px;
		line-height: 1.5;
		color: var(--ink3);
	}
	.stage {
		position: relative;
		flex: 1;
		min-width: 0;
	}
	.datepick {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
	}
	.hint {
		margin: 6px 0 0;
		font-size: 13px;
		color: var(--ink3);
	}
	.map {
		position: absolute;
		inset: 0;
		background: var(--paper);
	}
	.checks,
	.keys {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 0 16px;
		margin-top: 10px;
	}
	.keys {
		gap: 6px 16px;
	}
	.checks label,
	.key {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 28px;
		font-size: 14px;
	}
	.key {
		min-height: 16px;
		font-size: 13px;
	}
	.checks label {
		cursor: pointer;
	}
	input[type='checkbox'] {
		appearance: none;
		flex-shrink: 0;
		display: grid;
		place-content: center;
		width: 14px;
		height: 14px;
		margin: 0;
		border: 1.5px solid var(--ink);
		cursor: pointer;
	}
	input[type='checkbox']:checked {
		background: var(--ink);
	}
	input[type='checkbox']:checked::after {
		content: '';
		width: 3px;
		height: 7px;
		margin-top: -2px;
		border: solid var(--on-ink);
		border-width: 0 1.5px 1.5px 0;
		transform: rotate(45deg);
	}
	summary {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		list-style: none;
		font-size: 14px;
		font-weight: 500;
		cursor: pointer;
	}
	summary .note {
		font-size: 12px;
		font-weight: 400;
		color: var(--ink3);
	}
	summary .note::after {
		content: ' ▸';
	}
	details[open] summary .note::after {
		content: ' ▾';
	}
	.plate {
		background: var(--paper);
		border: 1px solid var(--ink);
		padding: 10px 12px;
		font-size: 13px;
		line-height: 1.45;
	}
	.notice {
		position: absolute;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		display: grid;
		gap: 4px;
		max-width: min(420px, 80%);
	}
	.card {
		position: absolute;
		top: 20px;
		left: 24px;
		display: grid;
		gap: 2px;
		max-width: calc(100% - 100px);
		pointer-events: none;
	}
	.credit {
		position: absolute;
		left: 24px;
		right: 90px;
		bottom: 14px;
		margin: 0;
		font-size: 11px;
		color: var(--ink3);
	}
	@media (max-width: 800px) {
		.page {
			height: auto;
		}
		main {
			flex-direction: column-reverse;
		}
		.rail {
			width: 100%;
			border-right: 0;
			border-top: 1px solid var(--ink);
		}
		.stage {
			flex: none;
			height: 65dvh;
		}
	}
</style>
