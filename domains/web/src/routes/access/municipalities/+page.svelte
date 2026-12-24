<script lang="ts">
	import { onMount } from 'svelte';

	import {
		loadFrequency,
		loadMunicipalities,
		type Frequency,
		type Municipality,
		type MunicipalityLayer
	} from '#lib/access/data.ts';
	import {
		binEdges,
		binLabels,
		binOf,
		MUNICIPALITY_MEASURES,
		percent,
		rate,
		ramp,
		type MunicipalityMeasure
	} from '#lib/access/view.ts';
	import Header from '#lib/components/Header.svelte';
	import PageIntro from '#lib/components/PageIntro.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { MunicipalityMap } from '#lib/map/MunicipalityMap.ts';

	const OPTIONS = (Object.keys(MUNICIPALITY_MEASURES) as MunicipalityMeasure[]).map((value) => ({
		value,
		label: { r60: 'Reach', dph: 'Frequency', bus: 'Bus share', index: 'Index' }[value]
	}));
	const COMPONENTS: Record<string, string> = {
		reach: 'Places reached (30, 60, 90 min)',
		frequency: 'Departures per hour',
		modes: 'Number of modes',
		service_hours: 'Hours with a departure',
		hub_changes: 'Changes to the ten hubs'
	};

	let measure = $state<MunicipalityMeasure>('r60');
	let layer: MunicipalityLayer | undefined = $state.raw();
	let summary: Frequency | undefined = $state.raw();
	let error = $state('');
	let hover = $state<number | null>(null);
	let picked = $state<number | null>(null);
	let dark = $state(false);
	let container: HTMLElement;
	let map: MunicipalityMap | undefined;

	const byBfs = $derived.by(() => {
		const out: Record<number, Municipality> = {};
		for (const f of layer?.features ?? []) out[f.properties.bfs] = f.properties;
		return out;
	});
	const read = $derived(MUNICIPALITY_MEASURES[measure].of);
	const edges = $derived(binEdges(Object.values(byBfs).map(read)));
	const labels = $derived(binLabels(edges));
	const colours = $derived(ramp(dark));
	const shown = $derived(byBfs[hover ?? picked ?? -1]);

	$effect(() => {
		if (!layer) return;
		const bins: Record<number, number> = {};
		for (const m of Object.values(byBfs)) bins[m.bfs] = binOf(read(m), edges);
		map?.setMunicipalities(layer, bins, () => ramp(dark));
	});
	$effect(() => map?.setPicked(picked));

	const fail = (e: unknown) => (error = e instanceof Error ? e.message : String(e));

	onMount(() => {
		const sync = () => (dark = document.documentElement.dataset.theme === 'dark');
		sync();
		const watch = new MutationObserver(sync);
		watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
		map = new MunicipalityMap(container, {
			onHover: (bfs) => (hover = bfs),
			onClick: (bfs) => (picked = bfs === picked ? null : bfs)
		});
		Promise.all([loadMunicipalities(), loadFrequency()])
			.then(([l, s]) => {
				layer = l;
				summary = s;
			})
			.catch(fail);
		return () => {
			watch.disconnect();
			map?.destroy();
		};
	});
</script>

<svelte:head><title>Municipalities — Transit Intelligence</title></svelte:head>

<div class="page">
	<Header compact current="access" />
	<main>
		<aside class="rail" aria-label="Municipalities">
			<PageIntro path="/access/municipalities" />
			<div class="body">
				<section class="sect lead">
					<a class="back" href="/access">← Reach by hexagon</a>
					<div class="field-group">
						<span class="caps">Colour each municipality by</span>
						<Segmented
							label="Measure"
							options={OPTIONS}
							value={measure}
							onChange={(v) => (measure = v)}
						/>
					</div>
				</section>
				{#if error}
					<p class="sect error" role="alert">{error}</p>
				{:else if !layer || !summary}
					<p class="sect" role="status">Loading…</p>
				{:else}
					<section class="sect" aria-label="Legend">
						<span class="caps">{MUNICIPALITY_MEASURES[measure].label}</span>
						<ol class="legend">
							{#each labels as label, i (i)}
								<li>
									<span class="swatch" style:background={colours[i]}></span>
									<span class="bin">{i}</span>
									<span>{label}</span>
								</li>
							{/each}
						</ol>
						<p class="hint">
							Of a municipality's stations, the figures are those of the best-reaching one (reach)
							or the busiest one (frequency). Weekday, 12:00. The
							<span class="outline">orange outline</span> marks the {summary.bottom_decile
								.municipalities} municipalities whose R(60) is {summary.bottom_decile.r60_threshold} or
							lower: the lowest tenth.
						</p>
					</section>

					<section class="sect">
						<span class="caps">The lowest tenth of R(60)</span>
						<table class="t">
							<thead>
								<tr><th></th><th>Lowest tenth</th><th>All</th></tr>
							</thead>
							<tbody>
								<tr>
									<th>Bus is the only mode</th>
									<td>{percent(summary.bottom_decile.bus_only_share.decile)}</td>
									<td>{percent(summary.bottom_decile.bus_only_share.all)}</td>
								</tr>
								<tr>
									<th>Departures per hour (median)</th>
									<td>{rate(summary.bottom_decile.median_departures_per_hour.decile)}</td>
									<td>{rate(summary.bottom_decile.median_departures_per_hour.all)}</td>
								</tr>
								<tr>
									<th>Reaches no hub in 4 h</th>
									<td>{percent(summary.bottom_decile.no_hub_within_4h_share.decile)}</td>
									<td>{percent(summary.bottom_decile.no_hub_within_4h_share.all)}</td>
								</tr>
								<tr>
									<th>Within 5 km of the border</th>
									<td>{percent(summary.bottom_decile.within_5_km_of_border_share.decile)}</td>
									<td>{percent(summary.bottom_decile.within_5_km_of_border_share.all)}</td>
								</tr>
							</tbody>
						</table>
						<p class="hint">Where they are, by share of the canton's municipalities:</p>
						<ul class="late">
							{#each summary.bottom_decile.by_canton.slice(0, 6) as row (row.canton)}
								<li>
									<strong>{row.canton}</strong>
									{row.len} of {row.all} ({percent(row.share_of_canton)})
								</li>
							{/each}
						</ul>
					</section>

					<section class="sect">
						<span class="caps">Fewest departures, with any service</span>
						<ol class="rows">
							{#each summary.lowest_frequency as row, i (row.bfs)}
								<li>
									<button type="button" onclick={() => (picked = row.bfs)}>
										<span class="n">{i + 1}</span>
										<span class="what">
											{row.name}
											<small>{row.canton} · {row.dep_weekday} departures a weekday</small>
										</span>
										<span class="value">{rate(row.dph_weekday)}</span>
									</button>
								</li>
							{/each}
						</ol>
						<p class="hint">
							Departures per hour from 06:00 to 22:00 at the busiest station, weekday.
						</p>
					</section>

					<section class="sect">
						<span class="caps">Bus only</span>
						<p class="hint lead-in">
							{summary.bus_only.municipalities} of {summary.municipalities_with_a_station} municipalities
							have no departure but a bus on a weekday.
						</p>
						<table class="t">
							<thead>
								<tr><th>Canton</th><th>Bus only</th><th>of</th></tr>
							</thead>
							<tbody>
								{#each summary.bus_only.by_canton as row (row.canton)}
									<tr>
										<th>{row.canton}</th>
										<td>{row.bus_only}</td>
										<td>{row.municipalities}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</section>

					<section class="sect">
						<span class="caps">A station, trains on some days only</span>
						<ul class="late">
							{#each summary.rail_on_some_days_only.list as row (row.bfs)}
								<li>
									<strong>{row.name}</strong>
									{row.canton}: trains on {row.rail_days} of 3 sampled days
								</li>
							{/each}
						</ul>
						<p class="hint">The days are a Tuesday, a Saturday and a Sunday of the timetable.</p>
					</section>

					<section class="sect">
						<span class="caps">The index</span>
						<p class="hint lead-in">
							The mean of five components, each a percentile rank among the municipalities, equal
							weights of {percent(summary.weights.weight_each)}, scaled to 100. The weights are not
							tuned. A score of one component is shown before any total.
						</p>
						<ul class="late">
							{#each summary.weights.components as c (c)}<li>{COMPONENTS[c] ?? c}</li>{/each}
						</ul>
						<p class="hint">{summary.weights.note}.</p>
					</section>
				{/if}
			</div>
			<footer>
				<span>
					Municipal boundaries: swisstopo swissBOUNDARIES3D. Timetable: opentransportdata.swiss.
					Departures are counted from the timetable only, with no population weighting.
				</span>
			</footer>
		</aside>
		<div class="stage">
			<div class="map" bind:this={container} aria-label="Map of Swiss municipalities"></div>
			{#if shown}
				<div class="tip" aria-live="polite">
					<strong>{shown.name} ({shown.canton})</strong>
					<span>
						Reach {shown.r30} · {shown.r60} · {shown.r90} places in 30 · 60 · 90 min
					</span>
					<span>
						{rate(shown.dph_weekday)} departures per hour on a weekday,
						{rate(shown.dph_saturday)} Saturday, {rate(shown.dph_sunday)} Sunday
					</span>
					<span>
						{shown.modes}
						{shown.modes === 1 ? 'mode' : 'modes'}{shown.bus_only ? ', bus only' : ''}; trains on
						{shown.rail_days} of 3 days
					</span>
					<span>
						{shown.hubs_reached} of 10 hubs within 4 h{shown.hub_changes === null
							? ''
							: `, median ${shown.hub_changes} change${shown.hub_changes === 1 ? '' : 's'}`}
					</span>
					<span>Index {Math.round(shown.index)} of 100</span>
				</div>
			{/if}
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
		display: flex;
		flex: 1;
		min-height: 480px;
	}
	.rail {
		display: flex;
		flex-direction: column;
		width: 480px;
		flex-shrink: 0;
		box-sizing: border-box;
		min-height: 0;
		border-right: 1px solid var(--ink);
	}
	.body {
		display: flex;
		flex: 1;
		flex-direction: column;
		gap: 20px;
		min-height: 0;
		padding-block: 16px;
		overflow-y: auto;
	}
	.body > :global(*) {
		flex-shrink: 0;
	}
	.sect {
		margin: 0;
		padding-inline: 24px;
	}
	.sect > .caps {
		display: block;
		margin-bottom: 8px;
	}
	.field-group {
		margin-top: 12px;
	}
	.back {
		font-size: 12px;
		color: var(--ink2);
	}
	.error {
		color: var(--ink);
		font-weight: 500;
	}
	footer {
		padding: 12px 24px 14px;
		border-top: 1px solid var(--ink);
		font-size: 11px;
		line-height: 1.5;
		color: var(--ink3);
	}
	.legend {
		display: grid;
		grid-template-columns: repeat(2, 1fr);
		gap: 6px 16px;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.legend li {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 13px;
	}
	.swatch {
		width: 22px;
		height: 14px;
		border: 1px solid var(--ink);
	}
	.bin {
		width: 10px;
		font-size: 11px;
		color: var(--ink3);
	}
	.outline {
		padding: 0 4px;
		border: 2px solid var(--accent);
	}
	.hint {
		margin: 8px 0 0;
		font-size: 12px;
		line-height: 1.4;
		color: var(--ink2);
	}
	.hint.lead-in {
		margin: 0 0 8px;
	}
	.t {
		width: 100%;
		border-collapse: collapse;
		font-size: 12px;
	}
	.t th,
	.t td {
		padding: 4px 6px;
		border-bottom: 1px solid var(--hair);
		text-align: right;
		font-weight: 400;
	}
	.t th:first-child {
		text-align: left;
		font-weight: 600;
	}
	.t thead th {
		font-size: 11px;
		color: var(--ink3);
	}
	.late {
		margin: 8px 0 0;
		padding: 0;
		list-style: none;
		font-size: 12px;
		line-height: 1.45;
		color: var(--ink2);
	}
	.rows {
		margin: 6px 0 0;
		padding: 0;
		list-style: none;
	}
	.rows li {
		border-bottom: 1px solid var(--hair);
	}
	.rows li > button {
		display: flex;
		align-items: center;
		gap: 12px;
		width: 100%;
		box-sizing: border-box;
		padding: 7px 8px;
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.rows li > button:hover {
		background: var(--band);
	}
	.n {
		width: 16px;
		font-size: 12px;
		color: var(--ink3);
	}
	.what {
		flex: 1;
		min-width: 0;
		font-size: 14px;
		font-weight: 500;
	}
	.what small {
		display: block;
		font-size: 11px;
		font-weight: 400;
		color: var(--ink3);
	}
	.value {
		font-size: 18px;
	}
	.stage {
		position: relative;
		flex: 1;
		min-width: 0;
	}
	.map {
		position: absolute;
		inset: 0;
		background: var(--paper);
	}
	.tip {
		position: absolute;
		left: 16px;
		bottom: 16px;
		display: grid;
		gap: 2px;
		max-width: 340px;
		padding: 10px 12px;
		border: 1px solid var(--ink);
		background: var(--paper);
		font-size: 12px;
		line-height: 1.4;
		pointer-events: none;
	}
	@media (max-width: 900px) {
		main {
			flex-direction: column-reverse;
		}
		.rail {
			width: auto;
			border-right: 0;
			border-top: 1px solid var(--ink);
		}
		.stage {
			min-height: 55dvh;
		}
	}
</style>
