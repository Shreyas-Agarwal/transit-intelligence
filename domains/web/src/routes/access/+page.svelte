<script lang="ts">
	import { onMount } from 'svelte';

	import {
		loadAccess,
		loadHexagons,
		loadOrigin,
		TAUS,
		type Access,
		type Hexagons,
		type Origin,
		type Tau
	} from '#lib/access/data.ts';
	import {
		binEdges,
		binLabels,
		binOf,
		cantonRows,
		lorenzPath,
		nearestStation,
		percent,
		pickRadius,
		ramp
	} from '#lib/access/view.ts';
	import Header from '#lib/components/Header.svelte';
	import PageIntro from '#lib/components/PageIntro.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { formatDate } from '#lib/data/dates.ts';
	import { AccessMap } from '#lib/map/AccessMap.ts';

	const MEASURES = [
		{ value: 'r', label: 'From here' },
		{ value: 'a', label: 'To here' }
	] as const;
	const TIMES = TAUS.map((t) => ({ value: t, label: `${t} min` }));
	const SIZES = [
		{ value: 7, label: '5 km² cells' },
		{ value: 6, label: '36 km² cells' }
	] as const;
	const GINIS = [6, 7, 8] as const;
	const MATCHES = 8;

	let container: HTMLDivElement;
	let measure = $state<'r' | 'a'>('r');
	let tau = $state<Tau>(60);
	let size = $state<number>(7);
	let giniAt = $state<number>(7);
	let data: Access | undefined = $state.raw();
	let hexagons: Hexagons | undefined = $state.raw();
	let map: AccessMap | undefined;
	let error = $state('');
	let hover = $state<number | null>(null);
	let query = $state('');
	let picked = $state<number | null>(null);
	let origin: Origin | undefined = $state.raw();
	let asking = $state(false);
	let dark = $state(false);

	const count = (n: number) => n.toLocaleString('en');
	const fail = (e: unknown) => (error = e instanceof Error ? e.message : String(e));

	const values = $derived(
		hexagons ? hexagons[`${measure}${tau}` as `r${Tau}` | `a${Tau}`] : ([] as number[])
	);
	/** The cells with a station set the edges; the others are not measured. */
	const edges = $derived(binEdges(values.filter((_, i) => hexagons!.stations[i]! > 0)));
	const labels = $derived(binLabels(edges));
	const colours = $derived(ramp(dark));
	const bins = $derived(
		hexagons ? values.map((v, i) => (hexagons!.stations[i]! > 0 ? binOf(v, edges) : 0)) : []
	);
	$effect(() => {
		if (hexagons && map) map.setHexagons(hexagons, bins);
	});

	const network = $derived(data?.network.national);
	const share = $derived(network ? network[`share_${tau}`] : 0);
	const inequality = $derived(data?.inequality.resolutions[String(giniAt)]);
	const lorenz = $derived(
		(data?.inequality.resolutions['7']?.[`r${tau}`]?.lorenz ?? []) as [number, number][]
	);
	const cantons = $derived(data ? cantonRows(data.stations, data.network) : []);
	const matches = $derived.by(() => {
		const text = query.trim().toLowerCase();
		if (!data || text.length < 2) return [];
		const found: number[] = [];
		for (let i = 0; i < data.stations.count && found.length < MATCHES; i++) {
			if (data.stations.name[i]!.toLowerCase().includes(text)) found.push(i);
		}
		return found;
	});

	const cell = $derived(hover === null || !hexagons ? null : hover);
	const reach = $derived.by(() => {
		const places = origin?.places ?? [];
		return TAUS.map((t) => places.filter((p) => p.minutes <= t).length);
	});

	async function choose(i: number) {
		if (!data) return;
		picked = i;
		query = '';
		const [lon, lat] = [data.stations.lon[i]!, data.stations.lat[i]!];
		asking = true;
		try {
			origin = await loadOrigin(data.stations.idx[i]!);
			if (picked === i) {
				map?.setOrigin({ lon, lat }, origin.places);
				map?.map.easeTo({ center: [lon, lat], zoom: Math.max(map.map.getZoom(), 7.2) });
			}
		} catch (e) {
			fail(e);
		} finally {
			asking = false;
		}
	}
	function clear() {
		picked = null;
		origin = undefined;
		map?.setOrigin(null, []);
	}

	$effect(() => {
		const wanted = size;
		if (!data || wanted === (hexagons && data.index.map_resolution)) return;
		loadHexagons(wanted)
			.then((h) => {
				if (wanted === size) hexagons = h;
			})
			.catch(fail);
	});

	onMount(() => {
		const sync = () => (dark = document.documentElement.dataset.theme === 'dark');
		sync();
		const watch = new MutationObserver(sync);
		watch.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
		map = new AccessMap(container, {
			onClick(lon, lat, zoom) {
				if (!data) return;
				const found = nearestStation(data.stations, lon, lat, pickRadius(zoom, lat));
				if (found !== null) void choose(found);
			},
			onHover: (c) => (hover = c)
		});
		loadAccess()
			.then((loaded) => {
				data = loaded;
				hexagons = loaded.hexagons;
			})
			.catch(fail);
		return () => {
			watch.disconnect();
			map?.destroy();
		};
	});
</script>

<svelte:head><title>Access — Transit Intelligence</title></svelte:head>

<div class="page">
	<Header compact current="access" />
	<main>
		<aside class="rail" aria-label="Access">
			<PageIntro path="/access" />
			<div class="body">
				<section class="sect lead">
					<div class="field-group">
						<span class="caps">Colour each hexagon by</span>
						<Segmented
							label="Measure"
							options={MEASURES}
							value={measure}
							onChange={(v) => (measure = v)}
						/>
					</div>
					<div class="field-group">
						<span class="caps">Travel time</span>
						<Segmented
							label="Travel time"
							options={TIMES}
							value={tau}
							onChange={(v) => (tau = v)}
						/>
					</div>
					<div class="field-group">
						<span class="caps">Hexagon size</span>
						<Segmented
							label="Hexagon size"
							options={SIZES}
							value={size}
							onChange={(v) => (size = v)}
						/>
					</div>
					<p class="hint">
						{measure === 'r'
							? `Places a person can reach from a station in the hexagon within ${tau} minutes (the median of the stations in it).`
							: `Places from which a station in the hexagon can be reached within ${tau} minutes (the median of the stations in it).`}
					</p>
				</section>

				{#if error}
					<p class="sect error" role="alert">{error}</p>
				{:else if !data}
					<p class="sect" role="status">Loading…</p>
				{:else}
					<section class="sect" aria-label="Legend">
						<span class="caps">
							{measure === 'r' ? 'Places reached' : 'Places that reach it'} in {tau} min
						</span>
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
							Hexagons without a station are paler. The bin number is printed with each colour.
						</p>
					</section>

					<section class="sect figures" aria-live="polite">
						<div class="figure">
							<strong>{percent(share)}</strong>
							<span>of all pairs of a station and a place in Switzerland are within {tau} min</span>
						</div>
						<div class="figure">
							<strong>{(inequality?.[`r${tau}`]?.gini ?? 0).toFixed(2)}</strong>
							<span>Gini of reach over the land, hexagons of resolution {giniAt}</span>
						</div>
					</section>

					<section class="sect">
						<span class="caps">Find a station</span>
						<input
							class="box"
							type="search"
							placeholder="Name of a station"
							aria-label="Find a station"
							bind:value={query}
						/>
						{#if matches.length}
							<ul class="rows">
								{#each matches as i (i)}
									<li>
										<button type="button" onclick={() => choose(i)}>
											<span class="what">
												{data.stations.name[i]}
												<small>{data.stations.canton[i]}</small>
											</span>
											<span class="value">{count(data.stations[`r${tau}`][i]!)}</span>
										</button>
									</li>
								{/each}
							</ul>
						{:else}
							<p class="hint">Or click a station on the map.</p>
						{/if}
					</section>

					{#if picked !== null}
						<section class="sect" aria-live="polite">
							<span class="caps">From {data.stations.name[picked]}</span>
							{#if asking}
								<p class="hint">Searching…</p>
							{:else if origin}
								<div class="figures">
									{#each TAUS as t, i (t)}
										<div class="figure">
											<strong>{count(reach[i]!)}</strong>
											<span>places in {t} min</span>
										</div>
									{/each}
								</div>
								<p class="hint">
									One departure at {origin.depart} on {formatDate(origin.date)}, found in
									{origin.took_ms} ms. Dots: large dark, within 30 min; middle, within 60; small, within
									90. The hexagon colours are the median over six departures.
								</p>
							{/if}
							<button type="button" class="quiet" onclick={clear}>Clear</button>
						</section>
					{/if}

					<section class="sect">
						<span class="caps">How unequal is it?</span>
						<Segmented
							label="Hexagon resolution of the Gini"
							options={GINIS.map((g) => ({ value: g, label: `Res ${g}` }))}
							value={giniAt}
							onChange={(v) => (giniAt = v)}
						/>
						<svg viewBox="0 0 220 150" class="lorenz" role="img" aria-label="Lorenz curve">
							<g transform="translate(34 6)">
								<path d="M0 130L180 0" class="diagonal" />
								<path d={lorenzPath(lorenz, 180, 130)} class="curve" />
								<path d="M0 130H180M0 0V130" class="axis" />
								<text x="0" y="146">0</text>
								<text x="180" y="146" text-anchor="end">all land</text>
								<text x="-4" y="133" text-anchor="end">0</text>
								<text x="-4" y="6" text-anchor="end">all</text>
							</g>
						</svg>
						<p class="hint">
							The curve is resolution 7, at {tau} min: the share of all reach held by the share of land
							with the least. The diagonal is equal access. A land hexagon with no station counts as zero,
							so finer hexagons give a higher Gini: resolutions 6, 7 and 8 read
							{GINIS.map((g) =>
								(data?.inequality.resolutions[String(g)]?.[`r${tau}`]?.gini ?? 0).toFixed(2)
							).join(', ')}.
						</p>
					</section>

					<section class="sect">
						<span class="caps">Cantons, lowest median first</span>
						<table class="cantons">
							<thead>
								<tr>
									<th scope="col">Canton</th>
									<th scope="col">Median R(60)</th>
									<th scope="col">None in 60</th>
									<th scope="col">Pairs in {tau}</th>
								</tr>
							</thead>
							<tbody>
								{#each cantons as row (row.canton)}
									<tr>
										<th scope="row">{row.canton}</th>
										<td>{count(row.median)}</td>
										<td>{percent(row.none)}</td>
										<td>{percent(row.share[`share_${tau}`])}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</section>

					<section class="sect">
						<span class="caps">Most and least reach in 60 min</span>
						<ol class="rows">
							{#each data.index.extremes.most_connected.slice(0, 5) as row, i (row.station_name)}
								<li class="row">
									<span class="n">{i + 1}</span>
									<span class="what">{row.station_name}<small>{row.canton}</small></span>
									<span class="value">{count(row.r60)}</span>
								</li>
							{/each}
						</ol>
					</section>
				{/if}
			</div>
			<footer>
				<span>
					What R counts: places other than the station's own that can be reached by timetabled
					public transport, where a station group is one place. Weekday, {data
						? `${formatDate(data.index.date)}, departures every 5 minutes from ${data.index.time}`
						: ''}.
				</span>
				<span>
					What it does not: the walk to the first stop or from the last (a change is a flat 2
					minutes), delays, and how many people or jobs are there. Every hexagon counts the same.
				</span>
			</footer>
		</aside>
		<div class="stage">
			<div class="map" bind:this={container}></div>
			{#if cell !== null && hexagons}
				<div class="tip" role="status">
					<strong>{hexagons.canton[cell] ?? 'Outside the cantons'}</strong>
					{#if hexagons.stations[cell] === 0}
						<span>No station in this hexagon</span>
					{:else}
						<span>{hexagons.stations[cell]} stations</span>
						<span>
							reach {count(hexagons.r30[cell]!)} · {count(hexagons.r60[cell]!)} ·
							{count(hexagons.r90[cell]!)} places in 30 · 60 · 90 min
						</span>
						<span>
							reached from {count(hexagons.a30[cell]!)} · {count(hexagons.a60[cell]!)} ·
							{count(hexagons.a90[cell]!)} stations
						</span>
					{/if}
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
		margin-bottom: 12px;
	}
	.error {
		color: var(--ink);
		font-weight: 500;
	}
	footer {
		display: grid;
		gap: 4px;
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
	.figures {
		display: flex;
		gap: 16px;
	}
	.figure {
		flex: 1 1 0;
		display: grid;
		align-content: start;
		gap: 4px;
	}
	.figure strong {
		font-size: 30px;
		font-weight: 300;
		letter-spacing: -0.02em;
		line-height: 1.1;
	}
	.figure span {
		font-size: 12px;
		line-height: 1.35;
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
	.rows li > button,
	.rows li.row {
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
	}
	.rows li > button {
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
	input.box {
		width: 100%;
		height: 36px;
		box-sizing: border-box;
		padding: 0 12px;
		border: 1px solid var(--ink);
		border-radius: 0;
		background: var(--paper);
		color: var(--ink);
		font: inherit;
		font-size: 13px;
	}
	.hint {
		margin: 8px 0 0;
		font-size: 12px;
		line-height: 1.4;
		color: var(--ink2);
	}
	.quiet {
		margin-top: 8px;
		padding: 6px 12px;
		border: 1px solid var(--ink);
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 12px;
		font-weight: 500;
		cursor: pointer;
	}
	.lorenz {
		width: 100%;
		margin-top: 8px;
		font-size: 9px;
		fill: var(--ink3);
	}
	.lorenz .diagonal {
		fill: none;
		stroke: var(--mid);
		stroke-dasharray: 3 3;
	}
	.lorenz .curve {
		fill: none;
		stroke: var(--ink);
		stroke-width: 2;
	}
	.lorenz .axis {
		fill: none;
		stroke: var(--ink);
		stroke-width: 0.8;
	}
	.cantons {
		width: 100%;
		border-collapse: collapse;
		font-size: 12px;
	}
	.cantons th,
	.cantons td {
		padding: 4px 6px;
		border-bottom: 1px solid var(--hair);
		text-align: right;
		font-weight: 400;
	}
	.cantons th:first-child {
		text-align: left;
		font-weight: 600;
	}
	.cantons thead th {
		font-size: 11px;
		color: var(--ink3);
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
