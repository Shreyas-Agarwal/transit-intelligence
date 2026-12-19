<script lang="ts">
	import { onMount, untrack } from 'svelte';

	import { startAnalysis } from '#lib/analysis/client.ts';
	import { SHUTTLE } from '#lib/analysis/closure.ts';
	import type { Pair, Ride, Scenario, Shuttle } from '#lib/analysis/graph.ts';
	import type { Results } from '#lib/analysis/messages.ts';
	import type { Day } from '#lib/analysis/queries.ts';
	import {
		contextOf,
		cutNote,
		cutsOf,
		minutes,
		percent,
		ranks,
		type CutRow
	} from '#lib/analysis/view.ts';
	import BandBars from '#lib/components/BandBars.svelte';
	import Header from '#lib/components/Header.svelte';
	import PageIntro from '#lib/components/PageIntro.svelte';
	import Scatter from '#lib/components/Scatter.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { formatDate } from '#lib/data/dates.ts';
	import { BAND_CHOICES, type Band } from '#lib/data/filters.ts';
	import { ensureCity } from '#lib/city.svelte.ts';
	import { loadNetwork, type AnalysisData, type Network } from '#lib/data/network.ts';
	import {
		EMPTY_DRAWING,
		type Drawing,
		type ImpactLayer,
		type Pick
	} from '#lib/map/ImpactLayer.ts';
	import { NetworkMap } from '#lib/map/NetworkMap.ts';

	const TABS = [
		{ value: 'weak', label: 'Weak points' },
		{ value: 'closure', label: 'Closure' }
	] as const;
	const DAYS: { value: Day; label: string }[] = [
		{ value: 'weekdays', label: 'Mon–Fri' },
		{ value: 'saturday', label: 'Saturday' },
		{ value: 'sunday', label: 'Sunday' }
	];
	const WALKS = [
		{ value: 0, label: 'Listed transfers' },
		{ value: 250, label: 'Up to 250 m' },
		{ value: 400, label: 'Up to 400 m' }
	];
	const KINDS = [
		{ value: 'station', label: 'Stations' },
		{ value: 'link', label: 'Links' }
	] as const;
	const SHOWN = 6;
	/** A tenth of a minute: less than this would read as no loss at all. */
	const NOTICEABLE_S = 6;
	const OPEN: Scenario = { stations: [], links: [], shuttles: [] };

	let container: HTMLDivElement;
	let tab = $state<(typeof TABS)[number]['value']>('weak');
	let day = $state<Day>('weekdays');
	let band = $state<Band>('am_peak');
	let walk = $state(250);
	let kind = $state<CutRow['kind']>('station');
	let all = $state(false);
	let chosen = $state('');

	let network: Network | undefined = $state.raw();
	let data: AnalysisData | undefined = $state.raw();
	let layer: ImpactLayer | undefined = $state.raw();
	let analysis: ReturnType<typeof startAnalysis> | undefined;
	/** The rides of the context the worker holds; replaced when the filters change. */
	let loaded: { rides: Ride[] } | undefined = $state.raw();
	let scenario: Scenario = $state.raw(OPEN);
	let impact = $state.raw<Results['impact'] | null>(null);
	let suggestions: Results['shuttles'] = $state.raw([]);
	let order: Results['reopen'] = $state.raw([]);
	let working = $state(false);
	let error = $state('');

	const fail = (e: unknown) => (error = e instanceof Error ? e.message : String(e));
	const count = (n: number) => n.toLocaleString('en');
	const context = $derived({ day, band, walk });

	const places = $derived(new Map(network?.stations.map((s) => [s.key, s])));
	const inside = $derived(new Set(data?.stations.filter((s) => s.inside).map((s) => s.key)));
	const rank = $derived(ranks(data?.betweenness ?? new Map()));
	const name = (key: number) => places.get(key)?.name ?? 'Unnamed station';
	const pairName = ([a, b]: Pair) => `${name(a)} – ${name(b)}`;
	const id = (a: number, b: number) => (a < b ? `${a}:${b}` : `${b}:${a}`);
	const shapes = $derived(
		new Map(network?.edges.map((e) => [id(e.source, e.target), e.coordinates]))
	);
	const shape = (a: number, b: number): [number, number][] => {
		const known = shapes.get(id(a, b));
		if (known) return known;
		const [from, to] = [places.get(a), places.get(b)];
		return from && to
			? [
					[from.lon, from.lat],
					[to.lon, to.lat]
				]
			: [];
	};
	const spots = (keys: Iterable<number>) =>
		[...keys].flatMap((key) => {
			const at = places.get(key);
			return at ? [{ key, lon: at.lon, lat: at.lat }] : [];
		});
	const middle = (key: number, [a, b]: Pair) => {
		const line = shape(a, b);
		const [from, to] = [line[0]!, line.at(-1)!];
		return { key, lon: (from[0] + to[0]) / 2, lat: (from[1] + to[1]) / 2 };
	};

	/** Each running pair once. */
	const running = $derived.by(() => {
		const pairs: Record<string, Pair> = {};
		for (const { source, target } of loaded?.rides ?? []) {
			if (source !== target) pairs[id(source, target)] = [source, target];
		}
		return Object.values(pairs);
	});

	// Weak points.
	const figures = $derived(data && contextOf(data.contexts, context));
	const rows = $derived(data ? cutsOf(data.cuts, context, kind) : []);
	const rowId = (row: CutRow) => `${row.station}:${row.other}`;
	const selected = $derived(rows.find((row) => rowId(row) === chosen) ?? rows[0]);
	const rowName = (row: CutRow) =>
		row.other === null ? name(row.station) : pairName([row.station, row.other]);
	const points = $derived.by(() => {
		if (!data) return [];
		const cuts = new Map(
			cutsOf(data.cuts, context, 'station').map((row) => [row.station, row.cut.length])
		);
		return [...inside].map((key) => ({
			key,
			name: name(key),
			rank: rank.get(key) ?? 0,
			cut: cuts.get(key) ?? 0
		}));
	});
	const bars = $derived(
		BAND_CHOICES.filter((c) => c.value !== 'all').map((c) => ({
			value: c.value,
			label: c.name,
			count: (data && contextOf(data.contexts, { day, band: c.value, walk })?.station_cuts) || 0
		}))
	);

	function show(row: CutRow) {
		chosen = rowId(row);
		const at = [row.station, ...(row.other === null ? [] : [row.other]), ...row.cut];
		layer?.focus(spots(at));
	}

	// The first view takes in the region and whatever is selected, which may reach beyond it.
	let framed = false;
	$effect(() => {
		const row = selected;
		if (framed || !layer || !loaded || !row) return;
		framed = true;
		layer.focus(spots([...inside, row.station, ...row.cut]), 60);
	});

	// Closure.
	const closed = $derived(scenario.stations.length + scenario.links.length);
	const byName = $derived(new Map(network?.stations.map((s) => [s.name, s.key])));

	function change(next: Partial<Scenario>) {
		const merged = { ...scenario, ...next };
		scenario = merged.stations.length + merged.links.length ? merged : OPEN;
	}
	function toggleStation(key: number) {
		const rest = scenario.stations.filter((k) => k !== key);
		change({ stations: rest.length < scenario.stations.length ? rest : [...rest, key] });
	}
	function closeByName(event: Event & { currentTarget: HTMLInputElement }) {
		const key = byName.get(event.currentTarget.value);
		if (key === undefined) return;
		event.currentTarget.value = '';
		if (!scenario.stations.includes(key)) toggleStation(key);
		layer?.focus(spots(scenario.stations));
	}
	function pick(found: Pick) {
		if (tab === 'closure') {
			if ('station' in found) toggleStation(found.station);
			else if (!scenario.links.some((l) => id(...l) === id(...found.link))) {
				change({ links: [...scenario.links, found.link] });
			}
			return;
		}
		const row = rows.find((r) =>
			'station' in found
				? r.other === null && r.station === found.station
				: r.other !== null && id(r.station, r.other) === id(...found.link)
		);
		if (row) chosen = rowId(row);
	}
	function addShuttle(shuttle: Shuttle) {
		change({ shuttles: [...scenario.shuttles, shuttle] });
		layer?.focus(spots([shuttle.a, shuttle.b]));
	}
	const removeShuttle = (shuttle: Shuttle) =>
		change({ shuttles: scenario.shuttles.filter((s) => s !== shuttle) });

	const losers = $derived(
		(impact?.places ?? []).filter((p) => p.addedSeconds >= NOTICEABLE_S).slice(0, 3)
	);

	// The map's drawing of whichever tab is open.
	const drawing = $derived.by((): Drawing => {
		if (!loaded) return EMPTY_DRAWING;
		const line = ([a, b]: Pair) => ({ source: a, target: b, coordinates: shape(a, b) });
		const touching = (keys: Set<number>) =>
			running.filter(([a, b]) => keys.has(a) || keys.has(b)).map(([a, b]) => shape(a, b));
		const named = (key: number, text = name(key)) => {
			const at = places.get(key);
			return at ? [{ name: text, lon: at.lon, lat: at.lat }] : [];
		};

		if (tab === 'weak') {
			const row = selected;
			const gone = new Set(row?.cut);
			const pair: Pair | null = row && row.other !== null ? [row.station, row.other] : null;
			const apart = new Set(row && !pair ? [...gone, row.station] : gone);
			return {
				...EMPTY_DRAWING,
				base: running.map(line),
				bridges: kind === 'link' ? rows.map((r) => shape(r.station, r.other ?? r.station)) : [],
				lost: [...touching(apart), ...(pair ? [shape(...pair)] : [])],
				diamonds:
					kind === 'station'
						? rows
								.filter((r) => r !== row && !gone.has(r.station))
								.flatMap((r) => spots([r.station]).map((s) => ({ ...s, size: r.cut.length })))
						: [],
				cutOff: spots(gone),
				closed: !row ? [] : pair ? [middle(row.station, pair)] : spots([row.station]),
				labels: row ? named(row.station, `${rowName(row)} · cuts off ${row.cut.length}`) : []
			};
		}

		const shut = new Set(scenario.links.map((l) => id(...l)));
		const gone = new Set(impact?.cutOff);
		const down = new Set(scenario.stations);
		return {
			...EMPTY_DRAWING,
			base: running.filter((l) => !shut.has(id(...l))).map(line),
			lost: [...touching(new Set([...gone, ...down])), ...scenario.links.map((l) => shape(...l))],
			shuttles: scenario.shuttles.map((s) => shape(s.a, s.b)),
			stations: spots(new Set(running.flat())).filter((s) => !down.has(s.key)),
			cutOff: spots(gone),
			closed: [...spots(down), ...scenario.links.map((l) => middle(l[0], l))],
			labels: [
				...scenario.stations.flatMap((key) => named(key)),
				...scenario.shuttles.flatMap((s) => [...named(s.a), ...named(s.b)])
			]
		};
	});
	$effect(() => layer?.draw(drawing));

	// Hand the worker the rides and walks of the filtered context.
	let latestContext = 0;
	$effect(() => {
		const current = data;
		const wanted = context;
		if (!current) return;
		const ticket = ++latestContext;
		Promise.all([current.rides(wanted.day, wanted.band), current.walks(wanted.walk)])
			.then(async ([rides, walks]) => {
				if (ticket !== latestContext) return;
				await analysis?.ask({ type: 'load', stations: current.stations, rides, walks });
				if (ticket === latestContext) loaded = { rides };
			})
			.catch(fail);
	});

	// Work out the closure again when it, or the context, changes.
	let latestRun = 0;
	$effect(() => {
		const wanted = scenario;
		const ready = loaded;
		const ticket = ++latestRun;
		untrack(() => {
			impact = null;
			suggestions = [];
			order = [];
			working = false;
		});
		const worker = analysis;
		if (!ready || !worker || !(wanted.stations.length + wanted.links.length)) return;
		working = true;
		const current = () => ticket === latestRun;
		void (async () => {
			const found = await worker.ask({ type: 'impact', scenario: wanted });
			if (!current()) return;
			impact = found;
			const shuttles = await worker.ask({ type: 'shuttles', scenario: wanted });
			if (!current()) return;
			suggestions = shuttles;
			if (wanted.stations.length + wanted.links.length > 1) {
				const reopen = await worker.ask({ type: 'reopen', scenario: wanted });
				if (!current()) return;
				order = reopen;
			}
			working = false;
		})().catch(fail);
	});

	onMount(() => {
		// `/analysis?view=closure` opens the second tab.
		if (new URLSearchParams(location.search).get('view') === 'closure') tab = 'closure';
		let gone = false;
		let map: NetworkMap | undefined;
		let opened: Network | undefined;
		analysis = startAnalysis();
		ensureCity()
			.then((chosen) => loadNetwork(chosen.id))
			.then(async (found) => {
				opened = found;
				const extra = await found.analysis();
				if (gone) return found.close();
				map = new NetworkMap(container, found.meta.region, () => {});
				layer = map.impact(pick);
				network = found;
				data = extra;
			})
			.catch(fail);
		return () => {
			gone = true;
			layer?.destroy();
			map?.destroy();
			analysis?.close();
			void opened?.close();
		};
	});
</script>

<svelte:head><title>Analysis — Transit Intelligence</title></svelte:head>

{#snippet key(shape: 'diamond' | 'closed' | 'cut' | 'bridge' | 'shuttle', text: string)}
	<span class="key">
		<svg width="24" height="14" aria-hidden="true">
			{#if shape === 'diamond'}
				<path d="M12 2l5 5-5 5-5-5z" style="fill: var(--ink)" />
			{:else if shape === 'closed'}
				<rect x="5" width="14" height="14" style="fill: var(--accent)" />
				<path d="M9 4l6 6M15 4l-6 6" stroke="#0a0a0a" stroke-width="1.8" />
			{:else if shape === 'cut'}
				<path d="M0 7H24" stroke-dasharray="5 4" style="stroke: var(--accent)" stroke-width="2.2" />
				<circle
					cx="12"
					cy="7"
					r="4.5"
					style="fill: var(--paper); stroke: var(--accent)"
					stroke-width="2"
				/>
			{:else if shape === 'bridge'}
				<path d="M0 7H24" style="stroke: var(--ink)" stroke-width="2.6" />
			{:else}
				<path d="M0 4H24M0 10H24" style="stroke: var(--ink)" stroke-width="1.8" />
			{/if}
		</svg>
		{text}
	</span>
{/snippet}

{#snippet figure(value: string, text: string)}
	<div class="figure">
		<strong>{value}</strong>
		<span>{text}</span>
	</div>
{/snippet}

<div class="page">
	<Header compact current="analysis" />
	<main>
		<aside class="rail" aria-label="Analysis">
			<PageIntro path="/analysis" />
			<div class="tabs">
				<Segmented
					label="View"
					options={TABS}
					value={tab}
					height={40}
					onChange={(v) => (tab = v)}
				/>
			</div>

			<div class="body">
				<section class="sect">
					<div class="field-group">
						<span class="caps">Weekday</span>
						<Segmented label="Weekday" options={DAYS} value={day} onChange={(v) => (day = v)} />
					</div>
					<div class="field-group">
						<span class="caps">Time band</span>
						<Segmented
							label="Time band"
							options={BAND_CHOICES.map((c) => ({ value: c.value, label: c.name }))}
							value={band}
							onChange={(v) => (band = v)}
						/>
					</div>
					<div class="field-group">
						<span class="caps">A short walk counts as a connection</span>
						<Segmented
							label="Walking limit"
							options={WALKS}
							value={walk}
							onChange={(v) => (walk = v)}
						/>
					</div>
				</section>

				{#if tab === 'weak'}
					{#if figures}
						<section class="sect figures">
							{@render figure(
								percent(figures.station_cuts / Math.max(1, figures.stations)),
								`of stations are single points of failure (${count(figures.station_cuts)} of ${count(figures.stations)})`
							)}
							{@render figure(
								percent(figures.link_cuts / Math.max(1, figures.links)),
								`of links are the only way across (${count(figures.link_cuts)} of ${count(figures.links)})`
							)}
							{@render figure(
								percent(figures.departures_behind / Math.max(1, figures.departures)),
								'of departures sit behind one of those stations'
							)}
						</section>
					{/if}
					<section class="sect">
						<span class="caps">If this closed, who is cut off?</span>
						<Segmented
							label="List"
							options={KINDS}
							value={kind}
							height={32}
							onChange={(v) => {
								kind = v;
								if (selected) show(selected);
							}}
						/>
						<ol class="rows">
							{#each all ? rows : rows.slice(0, SHOWN) as row, i (rowId(row))}
								<li>
									<button type="button" aria-pressed={row === selected} onclick={() => show(row)}>
										<span class="n">{i + 1}</span>
										<span class="what">
											<span>{rowName(row)}</span>
											<small>
												{#if row.other === null}betweenness rank {rank.get(row.station)} ·{/if}
												{Math.round(row.departures)} departures behind it
												{band === 'all' ? 'a day' : 'in this band'}
											</small>
											{#if cutNote(row.cut, inside)}
												<small class="note">{cutNote(row.cut, inside)}</small>
											{/if}
										</span>
										<span class="value">
											{row.cut.length}<small>{row.cut.length === 1 ? 'station' : 'stations'}</small>
										</span>
									</button>
								</li>
							{:else}
								<li class="empty">{data ? 'Nothing is cut off.' : 'Loading…'}</li>
							{/each}
						</ol>
						{#if rows.length > SHOWN}
							<button type="button" class="quiet" onclick={() => (all = !all)}>
								{all ? 'Show fewer' : `Show all ${rows.length}`}
							</button>
						{/if}
					</section>
					<section class="sect">
						<span class="caps">Important is not the same as fragile</span>
						<Scatter
							{points}
							onPick={(found) => {
								kind = 'station';
								const row =
									data && cutsOf(data.cuts, context, 'station').find((r) => r.station === found);
								if (row) show(row);
							}}
						/>
						<p class="hint">
							Stations cut off when each station closes, against how central it is.
						</p>
					</section>
					<section class="sect">
						<span class="caps">Single points of failure by time band</span>
						<BandBars {bars} value={band} onPick={(v) => (band = v)} />
					</section>
				{:else}
					<section class="sect">
						<span class="caps">Closed</span>
						<ul class="chips">
							{#each scenario.stations as station (station)}
								<li>
									<span>{name(station)}</span>
									<button
										type="button"
										aria-label="Reopen {name(station)}"
										onclick={() => toggleStation(station)}
									>
										×
									</button>
								</li>
							{/each}
							{#each scenario.links as link (id(...link))}
								<li>
									<span>{pairName(link)} <small>link</small></span>
									<button
										type="button"
										aria-label="Reopen {pairName(link)}"
										onclick={() => change({ links: scenario.links.filter((l) => l !== link) })}
									>
										×
									</button>
								</li>
							{/each}
						</ul>
						<input
							class="box"
							list="station-names"
							placeholder="Close a station by name"
							aria-label="Close a station by name"
							onchange={closeByName}
						/>
						<datalist id="station-names">
							{#each [...byName.keys()].sort() as option (option)}
								<option value={option}></option>
							{/each}
						</datalist>
						<p class="hint">Or click a station or link on the map.</p>
						{#if closed}
							<button type="button" class="quiet" onclick={() => (scenario = OPEN)}>
								Reopen everything
							</button>
						{/if}
					</section>

					{#if working && !impact}
						<p class="sect" role="status">Working out the journeys…</p>
					{/if}
					{#if impact}
						<section class="sect figures" aria-live="polite">
							{@render figure(
								percent(impact.unreachable),
								`of station pairs can no longer reach each other (${count(impact.cutOff.length)} stations cut off)`
							)}
							{@render figure(percent(impact.slower), 'of pairs take over a minute longer')}
							{@render figure(
								`+${minutes(impact.meanAddedSeconds)} min`,
								'on average for those slower pairs'
							)}
						</section>
						{#if losers.length}
							<section class="sect">
								<span class="caps">Places that lose most</span>
								<ol class="rows">
									{#each losers as place, i (place.key)}
										<li class="row">
											<span class="n">{i + 1}</span>
											<span class="what">
												<span>{name(place.key)}</span>
												<small>average over journeys into this station</small>
											</span>
											<span class="value">+{minutes(place.addedSeconds, 2)}<small>min</small></span>
										</li>
									{/each}
								</ol>
							</section>
						{/if}
						<section class="sect">
							<span class="caps">
								Temporary link: shuttle of up to {SHUTTLE.maxMetres / 1000} km
							</span>
							<ul class="rows">
								{#each scenario.shuttles as shuttle (id(shuttle.a, shuttle.b))}
									<li class="row on">
										<span class="what">
											<span>{pairName([shuttle.a, shuttle.b])}</span>
											<small>{Math.round(shuttle.metres / 10) * 10} m · added</small>
										</span>
										<button type="button" class="small" onclick={() => removeShuttle(shuttle)}>
											Remove
										</button>
									</li>
								{/each}
								{#each suggestions as s (id(s.shuttle.a, s.shuttle.b))}
									<li class="row">
										<span class="what">
											<span>{pairName([s.shuttle.a, s.shuttle.b])}</span>
											<small>
												{Math.round(s.shuttle.metres / 10) * 10} m ·
												{#if s.reconnected}reconnects {s.reconnected} stations ·{/if}
												{percent(s.after.slower)} of pairs still slower, by {minutes(
													s.after.meanAddedSeconds
												)} min
											</small>
										</span>
										<button type="button" class="small" onclick={() => addShuttle(s.shuttle)}>
											Add
										</button>
									</li>
								{:else}
									<li class="empty">
										{working ? 'Looking for shuttles…' : 'No further shuttle helps.'}
									</li>
								{/each}
							</ul>
						</section>
						{#if order.length}
							<section class="sect">
								<span class="caps">Reopen which first?</span>
								<ol class="rows">
									{#each order as option, i (option.station ?? id(...option.link!))}
										<li class="row" class:on={i === 0}>
											<span class="n">{i + 1}</span>
											<span class="what">
												<span>
													{option.station !== undefined
														? name(option.station)
														: pairName(option.link!)}
												</span>
												<small>
													then {percent(option.after.unreachable)} of pairs unreachable,
													{percent(option.after.slower)} slower
												</small>
											</span>
										</li>
									{/each}
								</ol>
							</section>
						{/if}
					{/if}
				{/if}
			</div>

			<footer>
				<span>
					Stops and timetable only: no disruptions or passenger numbers. A link runs when it
					averages a trip a day. A closed station means trains pass without stopping, and non-stop
					services on the same track stay open. Waiting and changing are not counted. Walks are
					straight lines.
					{#if tab === 'closure'}
						A shuttle takes {SHUTTLE.detour} times the straight distance at {SHUTTLE.metresPerSecond}
						m/s, after {SHUTTLE.waitSeconds / 60} minutes' wait.
					{/if}
				</span>
				{#if network}
					<span>
						Snapshot {formatDate(network.meta.snapshot)} · Contract v{network.meta.contract_version}
					</span>
				{/if}
			</footer>
		</aside>

		<div class="stage">
			<div class="map" bind:this={container}></div>
			<div class="legend plate">
				{#if tab === 'weak'}
					{#if kind === 'station'}
						{@render key('diamond', 'Single point of failure')}
					{:else}
						{@render key('bridge', 'Only way across')}
					{/if}
				{/if}
				{@render key('closed', 'Closed')}
				{@render key('cut', 'Cut off')}
				{#if tab === 'closure'}{@render key('shuttle', 'Temporary shuttle')}{/if}
			</div>
			{#if error}
				<div class="plate notice" role="alert">
					<strong>The analysis could not be shown.</strong>
					<span>{error}</span>
				</div>
			{:else if !loaded}
				<div class="plate notice" role="status">Loading the network…</div>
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
	.tabs {
		padding: 16px 24px;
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
	.sect {
		margin: 0;
		padding-inline: 24px;
	}
	.sect > .caps {
		margin-bottom: 8px;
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
	.rows,
	.chips {
		margin: 6px 0 0;
		padding: 0;
		list-style: none;
	}
	.rows li {
		border-bottom: 1px solid var(--hair);
	}
	.rows li > button:not(.small),
	.rows li.row {
		display: flex;
		align-items: center;
		gap: 12px;
		width: 100%;
		box-sizing: border-box;
		padding: 7px 8px;
		border-left: 0;
		border-right: 0;
		border-top: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		text-align: left;
	}
	.rows li > button:not(.small) {
		border-bottom: 0;
		cursor: pointer;
	}
	.rows li > button[aria-pressed='true'],
	.rows li.on {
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
	.what small,
	.value small {
		display: block;
		font-size: 11px;
		font-weight: 400;
		color: var(--ink3);
	}
	.what small.note {
		color: var(--ink2);
		font-style: italic;
	}
	.value {
		text-align: right;
		font-size: 18px;
	}
	.empty {
		padding: 10px 8px;
		font-size: 13px;
		color: var(--ink3);
	}
	.chips li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		min-height: 40px;
		margin-bottom: 8px;
		padding-left: 12px;
		border: 1px solid var(--ink);
		font-size: 14px;
		font-weight: 500;
	}
	.chips button {
		align-self: stretch;
		width: 40px;
		border: 0;
		background: transparent;
		color: var(--ink);
		font-size: 18px;
		cursor: pointer;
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
	.quiet,
	.small {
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
	.small {
		margin: 0;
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
	.plate {
		background: var(--paper);
		border: 1px solid var(--ink);
		padding: 10px 14px;
		font-size: 12px;
		line-height: 1.45;
	}
	.legend {
		position: absolute;
		top: 20px;
		left: 24px;
		right: 80px;
		width: fit-content;
		display: flex;
		flex-wrap: wrap;
		gap: 8px 18px;
	}
	.key {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.notice {
		position: absolute;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		display: grid;
		gap: 4px;
		max-width: min(420px, 80%);
		font-size: 13px;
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
	@media (max-width: 900px) {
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
