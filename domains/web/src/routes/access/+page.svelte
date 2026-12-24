<script lang="ts">
	import { onMount } from 'svelte';

	import {
		cellKey,
		DAYS,
		loadAccess,
		loadCells,
		loadClosureStations,
		loadHexagons,
		loadModeStations,
		loadOrigin,
		loadTemporalStations,
		REMOVALS,
		TAUS,
		type Access,
		type ClosureStations,
		type Day,
		type Hexagons,
		type ModeStations,
		type Origin,
		type Removal,
		type Tau,
		type TemporalStations,
		type Values
	} from '#lib/access/data.ts';
	import {
		binEdges,
		binLabels,
		binOf,
		clock,
		closureLosses,
		DAY_LABELS,
		diffBin,
		diffEdges,
		diffLabels,
		diverging,
		lorenzPath,
		nearestStation,
		percent,
		pickRadius,
		ramp,
		REMOVAL_LABELS,
		signed,
		usesText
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
	const MODES = [
		{ value: 'values', label: 'Values' },
		{ value: 'change', label: 'Change from' }
	] as const;
	const DAY_OPTIONS = DAYS.map((d) => ({ value: d, label: DAY_LABELS[d] }));
	const REMOVAL_OPTIONS: { value: Removal | 'none'; label: string }[] = [
		{ value: 'none', label: 'None' },
		{ value: 'bus', label: 'Bus' },
		{ value: 'rail', label: 'Rail' },
		{ value: 'tram', label: 'Tram' },
		{ value: 'ferry', label: 'Ferry' },
		{ value: 'cable', label: 'Cable' }
	];
	const GINIS = [6, 7, 8] as const;
	const MATCHES = 8;

	let container: HTMLDivElement;
	let measure = $state<'r' | 'a'>('r');
	let tau = $state<Tau>(60);
	let size = $state<number>(7);
	let giniAt = $state<number>(7);
	let day = $state<Day>('weekday');
	let time = $state('12:00');
	let mode = $state<'values' | 'change'>('values');
	let fromDay = $state<Day>('weekday');
	let fromTime = $state('06:00');
	/** A mode taken out of the network, which is computed for the baseline day and time only. */
	let without = $state<Removal | null>(null);
	/** A closed corridor or cut service, by name; the same, and never together with a mode. */
	let closed = $state<string | null>(null);
	let data: Access | undefined = $state.raw();
	let hexagons: Hexagons | undefined = $state.raw();
	/** The values loaded so far, by resolution and cell (a day and time, or a removed mode). */
	let cells = $state.raw<Record<string, Values>>({});
	let temporalStations: TemporalStations | undefined = $state.raw();
	let modeStations: ModeStations | undefined = $state.raw();
	let closureStations: ClosureStations | undefined = $state.raw();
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

	const grid = $derived(data?.index.grid ?? null);
	const timeOptions = $derived((grid?.times ?? [time]).map((t) => ({ value: t, label: t })));
	const baseDay: Day = 'weekday';
	const baseTime = $derived(data?.index.time ?? '12:00');
	/** The cell of what is taken out of the network, if anything is. */
	const takenOut = $derived(without ? `no_${without}` : closed ? `closed_${closed}` : null);
	const isTakenOut = (cell: string) => cell.startsWith('no_') || cell.startsWith('closed_');
	const change = $derived(mode === 'change' && (grid !== null || takenOut !== null));
	const nowCell = $derived(takenOut ?? cellKey(day, time));
	/** What a change is measured from: another day and time, or the whole network. */
	const thenCell = $derived(takenOut ? cellKey(baseDay, baseTime) : cellKey(fromDay, fromTime));
	const removalOf = (cell: string) =>
		cell.startsWith('no_')
			? data?.modes?.without[cell.slice(3) as Removal]
			: cell.startsWith('closed_')
				? data?.closures?.closed[cell.slice(7)]
				: undefined;

	function toBaseline() {
		day = baseDay;
		time = baseTime;
	}
	function takeOut(value: Removal | 'none') {
		without = value === 'none' ? null : value;
		closed = null;
		if (without) toBaseline();
	}
	function close(value: string) {
		closed = value || null;
		without = null;
		if (!closed) return;
		toBaseline();
		// A closure changes little of the country, so its map is of what is lost.
		mode = 'change';
	}

	const scenarios = $derived(data?.closures?.summary.scenarios ?? []);
	const corridors = $derived(
		scenarios.filter((s) => s.kind === 'corridor').sort((a, b) => b.r60_lost - a.r60_lost)
	);
	const services = $derived(scenarios.filter((s) => s.kind === 'service'));
	const interchanges = $derived(
		scenarios.filter((s) => s.kind === 'interchange').sort((a, b) => b.r60_lost - a.r60_lost)
	);
	const closure = $derived(scenarios.find((s) => s.slug === closed));
	/** What is taken out, as it reads after "with". */
	const disturbed = $derived(
		without
			? `without ${REMOVAL_LABELS[without]}`
			: closure
				? closure.kind === 'corridor'
					? `with ${closure.name} closed`
					: `with ${closure.name[0]!.toLowerCase() + closure.name.slice(1)}`
				: ''
	);

	// Values of the chosen cell, and of the one it is compared with.
	function need(resolution: number, cell: string) {
		const id = `${resolution}_${cell}`;
		if (!data || id in cells) return;
		// Without a grid the baseline is in the hexagon file itself.
		if (!grid && !isTakenOut(cell)) return;
		loadCells(resolution, cell)
			.then((values) => {
				cells = { ...cells, [id]: values };
			})
			.catch(fail);
	}
	$effect(() => {
		if (!hexagons) return;
		need(size, nowCell);
		if (change) need(size, thenCell);
	});
	const measureKey = $derived(`${measure}${tau}` as keyof Values);
	const valuesOf = (cell: string): Values | undefined => {
		if (!hexagons) return undefined;
		if (!grid && !isTakenOut(cell)) return hexagons;
		return cells[`${size}_${cell}`];
	};
	const shown = $derived(valuesOf(nowCell));
	const current = $derived(shown?.[measureKey]);
	const before = $derived(change ? valuesOf(thenCell)?.[measureKey] : undefined);
	/** Only cells with a station are measured. */
	const measured = (i: number) => hexagons!.stations[i]! > 0;

	const edges = $derived(
		current && hexagons ? binEdges(current.filter((_, i) => measured(i))) : []
	);
	const changes = $derived(current && before ? current.map((v, i) => v - before[i]!) : undefined);
	const changeEdges = $derived(
		changes && hexagons ? diffEdges(changes.filter((_, i) => measured(i))) : []
	);
	const labels = $derived.by(() => {
		if (!change) return binLabels(edges);
		// Taking something out never adds a place, so its legend has no gains.
		return diffLabels(changeEdges).slice(0, takenOut ? 4 : undefined);
	});
	const colours = $derived(change ? diverging(dark) : ramp(dark));
	const bins = $derived.by(() => {
		if (!hexagons || !current) return [];
		if (change) {
			if (!changes) return [];
			return changes.map((v, i) => (measured(i) ? diffBin(v, changeEdges) : 3));
		}
		return current.map((v, i) => (measured(i) ? binOf(v, edges) : 0));
	});
	$effect(() => {
		if (!hexagons || !map || bins.length !== hexagons.cells) return;
		const loss = change;
		map.setHexagons(hexagons, bins, () => (loss ? diverging() : ramp()));
	});

	const figuresOf = (cell: string) => removalOf(cell)?.figures ?? data?.figures[cell];
	const figures = $derived(figuresOf(nowCell));
	const figuresBefore = $derived(change ? figuresOf(thenCell) : undefined);
	const tauAt = $derived(TAUS.indexOf(tau));
	const share = $derived(figures?.share.CH?.[tauAt] ?? data?.network.national[`share_${tau}`] ?? 0);
	const shareBefore = $derived(figuresBefore?.share.CH?.[tauAt]);
	const gini = $derived(figures?.gini[String(giniAt)]?.[tauAt] ?? 0);
	const giniBefore = $derived(figuresBefore?.gini[String(giniAt)]?.[tauAt]);
	const lorenz = $derived(
		(figures?.lorenz[tauAt] ?? data?.inequality.resolutions['7']?.[`r${tau}`]?.lorenz ?? []) as [
			number,
			number
		][]
	);
	const giniList = $derived(
		GINIS.map((g) => (figures?.gini[String(g)]?.[tauAt] ?? 0).toFixed(2)).join(', ')
	);

	const rowsOf = (cell: string) =>
		new Map(
			(
				removalOf(cell)?.cantons ??
				(data?.temporal?.cantons ?? []).filter((r) => cellKey(r.day, r.time) === cell)
			).map((r) => [r.canton, r])
		);
	const cantons = $derived.by(() => {
		const now = rowsOf(nowCell);
		const was = change ? rowsOf(thenCell) : new Map();
		return [...now.values()]
			.filter((r) => r.canton !== 'CH')
			.sort((a, b) => a.median_r60 - b.median_r60 || a.canton.localeCompare(b.canton))
			.map((r) => ({
				...r,
				delta: was.has(r.canton) ? r.median_r60 - was.get(r.canton)!.median_r60 : null,
				pairs: figures?.share[r.canton]?.[tauAt] ?? 0
			}));
	});
	const floor = $derived(grid?.floor ?? 10);

	const matches = $derived.by(() => {
		const text = query.trim().toLowerCase();
		if (!data || text.length < 2) return [];
		const found: number[] = [];
		for (let i = 0; i < data.stations.count && found.length < MATCHES; i++) {
			if (data.stations.name[i]!.toLowerCase().includes(text)) found.push(i);
		}
		return found;
	});

	const cell = $derived(hover);
	const reach = $derived.by(() => {
		const places = origin?.places ?? [];
		return TAUS.map((t) => places.filter((p) => p.minutes <= t).length);
	});

	// A station's day: R(60) at each time, last and latest useful departures.
	const profile = $derived.by(() => {
		if (picked === null || !data || !temporalStations || !grid) return null;
		const row = temporalStations.idx.indexOf(data.stations.idx[picked]!);
		if (row < 0) return null;
		const at = (name: string) => temporalStations?.[name]?.[row] ?? null;
		return DAYS.map((d) => ({
			day: d,
			r60: grid.times.map((t) => at(`r60_${d}_${t.replace(':', '')}`)),
			last: at(`last_departure_${d}`),
			useful: at(`latest_useful_${d}`)
		}));
	});

	const withoutEach = $derived.by(() => {
		if (picked === null || !data || !modeStations) return null;
		const row = modeStations.idx.indexOf(data.stations.idx[picked]!);
		if (row < 0) return null;
		return (['all', ...REMOVALS] as const).map((m) => modeStations![m][row]!);
	});

	const closureEach = $derived.by(() => {
		if (picked === null || !data?.closures || !closureStations) return null;
		const row = closureStations.idx.indexOf(data.stations.idx[picked]!);
		if (row < 0) return null;
		const known = [...corridors, ...services];
		return {
			all: closureStations.all[row]!,
			losses: closureLosses(
				closureStations,
				row,
				known.map((s) => s.slug)
			)
				.slice(0, 5)
				.map((c) => ({ ...c, name: known.find((s) => s.slug === c.slug)!.name }))
		};
	});

	let asked = 0;
	async function ask(i: number) {
		if (!data) return;
		const turn = ++asked;
		const [lon, lat] = [data.stations.lon[i]!, data.stations.lat[i]!];
		asking = true;
		try {
			const found = await loadOrigin(data.stations.idx[i]!, day, time, without, closed);
			// A later question, or none, has taken its place.
			if (picked !== i || turn !== asked) return;
			origin = found;
			map?.setOrigin({ lon, lat }, found.places);
		} catch (e) {
			fail(e);
		} finally {
			if (turn === asked) asking = false;
		}
	}
	function choose(i: number) {
		if (!data) return;
		picked = i;
		query = '';
		map?.map.easeTo({
			center: [data.stations.lon[i]!, data.stations.lat[i]!],
			zoom: Math.max(map.map.getZoom(), 7.2)
		});
		if (grid && !temporalStations) loadTemporalStations().then((t) => (temporalStations = t), fail);
		if (data.index.without && !modeStations)
			loadModeStations().then((m) => (modeStations = m), fail);
		if (data.index.closed && !closureStations)
			loadClosureStations().then((c) => (closureStations = c), fail);
	}
	// The search follows the day and time chosen, and what is taken out.
	$effect(() => {
		void day;
		void time;
		void without;
		void closed;
		if (picked !== null) void ask(picked);
	});
	function clear() {
		picked = null;
		origin = undefined;
		map?.setOrigin(null, []);
	}

	$effect(() => {
		const wanted = size;
		if (!data) return;
		if (wanted === data.index.map_resolution) {
			hexagons = data.hexagons;
			return;
		}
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
				if (found !== null) choose(found);
			},
			onHover: (c) => (hover = c)
		});
		loadAccess()
			.then((loaded) => {
				data = loaded;
				hexagons = loaded.hexagons;
				time = loaded.index.time;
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
					<a class="to-municipalities" href="/access/municipalities">
						Frequency, modes and the lowest-served municipalities →
					</a>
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
					{#if data?.index.without}
						<div class="field-group">
							<span class="caps">Take out a mode</span>
							<Segmented
								label="Take out a mode"
								options={REMOVAL_OPTIONS}
								value={without ?? 'none'}
								onChange={takeOut}
							/>
						</div>
					{/if}
					{#if corridors.length}
						<div class="field-group">
							<label class="caps" for="closure">Close a corridor or cut a service</label>
							<select
								id="closure"
								class="box"
								value={closed ?? ''}
								onchange={(e) => close(e.currentTarget.value)}
							>
								<option value="">None</option>
								<optgroup label="Corridor closed to trains">
									{#each corridors as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}
								</optgroup>
								<optgroup label="Service cut">
									{#each services as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}
								</optgroup>
							</select>
						</div>
					{/if}
					{#if takenOut}
						<div class="field-group">
							<span class="caps">Show</span>
							<Segmented
								label="Show"
								options={[
									{ value: 'values', label: 'What is left' },
									{ value: 'change', label: 'What is lost' }
								]}
								value={mode}
								onChange={(v) => (mode = v)}
							/>
						</div>
						<p class="hint apart">
							{#if without}
								A thought experiment, {DAY_LABELS[baseDay]} from {baseTime} only: all {REMOVAL_LABELS[
									without
								]} are gone and nothing replaces them.
							{:else if closure}
								{DAY_LABELS[baseDay]} from {baseTime} only. {count(closure.cancelled_trips)} trips are
								cancelled from end to end{closure.kind === 'corridor'
									? ', also beyond the closed stretch'
									: ''}, and nothing replaces them: no short runs, no extra buses. The loss is an
								upper bound.
							{/if}
						</p>
					{:else if grid}
						<div class="field-group">
							<span class="caps">Day</span>
							<Segmented
								label="Day"
								options={DAY_OPTIONS}
								value={day}
								onChange={(v) => (day = v)}
							/>
						</div>
						<div class="field-group">
							<span class="caps">First departure</span>
							<Segmented
								label="First departure"
								options={timeOptions}
								value={time}
								onChange={(v) => (time = v)}
							/>
						</div>
						<div class="field-group">
							<span class="caps">Show</span>
							<Segmented label="Show" options={MODES} value={mode} onChange={(v) => (mode = v)} />
						</div>
						{#if change}
							<div class="field-group">
								<span class="caps">Change from</span>
								<Segmented
									label="Day to compare with"
									options={DAY_OPTIONS}
									value={fromDay}
									onChange={(v) => (fromDay = v)}
								/>
								<div class="below">
									<Segmented
										label="Time to compare with"
										options={timeOptions}
										value={fromTime}
										onChange={(v) => (fromTime = v)}
									/>
								</div>
							</div>
						{/if}
					{/if}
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
						{#if change && takenOut}
							{measure === 'r' ? 'Places reached' : 'Places that reach it'} within {tau} minutes {disturbed},
							less the same with the whole network (median of the stations in a hexagon).
						{:else if change}
							{measure === 'r' ? 'Places reached' : 'Places that reach it'} within {tau} minutes on
							{DAY_LABELS[day]} from {time}, less the same on {DAY_LABELS[fromDay]} from {fromTime}
							(median of the stations in a hexagon).
						{:else}
							{measure === 'r'
								? `Places a person can reach from a station in the hexagon within ${tau} minutes (the median of the stations in it).`
								: `Places from which a station in the hexagon can be reached within ${tau} minutes (the median of the stations in it).`}
						{/if}
					</p>
				</section>

				{#if error}
					<p class="sect error" role="alert">{error}</p>
				{:else if !data}
					<p class="sect" role="status">Loading…</p>
				{:else}
					<section class="sect" aria-label="Legend">
						<span class="caps">
							{#if change}
								Change in {measure === 'r' ? 'places reached' : 'places that reach it'}, {tau} min
							{:else}
								{measure === 'r' ? 'Places reached' : 'Places that reach it'} in {tau} min
							{/if}
						</span>
						{#if current && (!change || changes)}
							<ol class="legend">
								{#each labels as label, i (i)}
									{#if label}
										<li>
											<span class="swatch" style:background={colours[i]}></span>
											<span class="bin">{change ? i - 3 : i}</span>
											<span>{label}</span>
										</li>
									{/if}
								{/each}
							</ol>
						{:else}
							<p class="hint" role="status">Loading the hexagons…</p>
						{/if}
						<p class="hint">
							Hexagons without a station are paler. The bin number is printed with each colour{change
								? ', negative for a loss'
								: ''}.
						</p>
					</section>

					<section class="sect figures" aria-live="polite">
						<div class="figure">
							<strong>{percent(share)}</strong>
							<span>
								of all pairs of a station and a place in Switzerland are within {tau} min
								{#if shareBefore !== undefined}(was {percent(shareBefore)}){/if}
							</span>
						</div>
						<div class="figure">
							<strong>{gini.toFixed(2)}</strong>
							<span>
								Gini of reach over the land, hexagons of resolution {giniAt}
								{#if giniBefore !== undefined}(was {giniBefore.toFixed(2)}){/if}
							</span>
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
							{#if asking && !origin}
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
									One departure at {origin.depart} on {DAY_LABELS[origin.day]}
									{formatDate(origin.date)}, found in {origin.took_ms} ms. Dots: large dark, within 30
									min; middle, within 60; small, within 90. The hexagon colours are the median over six
									departures.
								</p>
							{/if}
							{#if closureEach}
								{#if closureEach.losses.length}
									<table class="cantons profile">
										<caption class="caps">Places reached in 60 min, by closure</caption>
										<thead>
											<tr>
												<th scope="col">Closed or cut</th>
												<th scope="col">Before</th>
												<th scope="col">After</th>
											</tr>
										</thead>
										<tbody>
											{#each closureEach.losses as c (c.slug)}
												<tr>
													<th scope="row">{c.name}</th>
													<td>{count(closureEach.all)}</td>
													<td class:quiet={c.after < floor}>{count(c.after)}</td>
												</tr>
											{/each}
										</tbody>
									</table>
								{:else}
									<p class="hint">None of the closures takes a place within 60 min from here.</p>
								{/if}
							{/if}
							{#if withoutEach}
								<table class="cantons profile">
									<caption class="caps">Places reached in 60 min without a mode</caption>
									<thead>
										<tr>
											<th scope="col">All</th>
											{#each REMOVALS as m (m)}<th scope="col">No {m}</th>{/each}
										</tr>
									</thead>
									<tbody>
										<tr>
											{#each withoutEach as v, i (i)}
												<td class:quiet={v < floor}>{count(v)}</td>
											{/each}
										</tr>
									</tbody>
								</table>
							{/if}
							{#if profile && grid}
								<table class="cantons profile">
									<caption class="caps">Places reached in 60 min, by departure</caption>
									<thead>
										<tr>
											<th scope="col"></th>
											{#each grid.times as t (t)}<th scope="col">{t}</th>{/each}
										</tr>
									</thead>
									<tbody>
										{#each profile as row (row.day)}
											<tr>
												<th scope="row">{DAY_LABELS[row.day]}</th>
												{#each row.r60 as v, i (i)}
													<td class:quiet={v !== null && v < floor}>
														{v === null ? '–' : count(v)}
													</td>
												{/each}
											</tr>
										{/each}
									</tbody>
								</table>
								<ul class="late">
									{#each profile as row (row.day)}
										<li>
											<strong>{DAY_LABELS[row.day]}:</strong>
											last departure {clock(row.last) ?? 'none'};
											{#if row.useful === null}
												no evening departure reaches {floor} places in 60 min
											{:else}
												a departure at {clock(row.useful)} still reaches {floor} or more places in 60
												min
											{/if}
										</li>
									{/each}
								</ul>
								<p class="hint">
									Counts under {floor} places are marked. The latest useful departure is searched every
									15 minutes from 19:00 and counts a walk to a nearby stop, so it can be later than the
									station's own last departure.
								</p>
							{/if}
							<button type="button" class="quiet" onclick={clear}>Clear</button>
						</section>
					{/if}

					{#if closure}
						<section class="sect" aria-live="polite">
							<span class="caps">What the closure does, journeys within 90 min</span>
							<div class="figures">
								<div class="figure">
									<strong>{percent(closure.lost)}</strong>
									<span>of the country's journeys cannot be made in 90 min any more</span>
								</div>
								<div class="figure">
									<strong>{percent(closure.diverted)}</strong>
									<span>
										need another route{#if closure.extra_minutes.later.p50 !== null}; where that is
											slower, by {closure.extra_minutes.later.p50} min in the middle case and {closure
												.extra_minutes.later.p90} or more for one in ten{/if}
									</span>
								</div>
							</div>
							{#if closure.links_most.length}
								<span class="caps">Where the diverted journeys go</span>
								<ol class="rows">
									{#each closure.links_most.slice(0, 5) as row, i (i)}
										<li class="row">
											<span class="n">{i + 1}</span>
											<span class="what">{row.a} – {row.b}<small>{row.mode}</small></span>
											<span class="value">+{count(row.gain)}</span>
										</li>
									{/each}
								</ol>
							{/if}
							{#if closure.changes_most.length}
								<span class="caps">Where they change instead</span>
								<ol class="rows">
									{#each closure.changes_most.slice(0, 5) as row, i (row.station)}
										<li class="row">
											<span class="n">{i + 1}</span>
											<span class="what">{row.station}</span>
											<span class="value">+{count(row.gain)}</span>
										</li>
									{/each}
								</ol>
							{/if}
							<p class="hint">
								A journey is one station, one of six departures and one place. It counts once,
								however many people make it.
							</p>
						</section>
					{/if}

					{#if data.closures}
						{@const single = data.closures.summary.alternatives}
						<section class="sect">
							<span class="caps">How much each corridor carries</span>
							<table class="cantons">
								<thead>
									<tr>
										<th scope="col">Closed</th>
										<th scope="col">R(60) lost</th>
										<th scope="col">Journeys lost</th>
										<th scope="col">Diverted</th>
									</tr>
								</thead>
								<tbody>
									{#each corridors as s (s.slug)}
										<tr>
											<th scope="row">{s.name}</th>
											<td>{percent(s.r60_lost)}</td>
											<td>{percent(s.lost)}</td>
											<td>{percent(s.diverted)}</td>
										</tr>
									{/each}
								</tbody>
							</table>
							<p class="hint apart">
								Shares of the whole country: R(60) summed over all stations, and journeys within 90
								min.
							</p>
							<span class="caps">Without changes at one station</span>
							<ol class="rows">
								{#each interchanges.slice(0, 5) as s, i (s.slug)}
									<li class="row">
										<span class="n">{i + 1}</span>
										<span class="what">{s.name}</span>
										<span class="value">−{percent(s.r60_lost)} R(60)</span>
									</li>
								{/each}
							</ol>
							<p class="hint">
								Close the one link most trips use at each station, and {count(
									single.losing_over_half
								)}
								of {count(single.stations)} stations lose more than half of their places within 60 min.
								At
								{count(single.only_link)} stations every trip uses that link, so closing it leaves only
								a walk to another stop.
							</p>
						</section>
					{/if}

					{#if data.modes}
						{@const modes = data.modes.summary}
						<section class="sect">
							<span class="caps">What the reach rests on, 60 min</span>
							<table class="cantons">
								<thead>
									<tr>
										<th scope="col">Without</th>
										<th scope="col">Pairs lost</th>
										<th scope="col">Among places still served</th>
										<th scope="col">Stations cut off</th>
									</tr>
								</thead>
								<tbody>
									{#each REMOVALS as m (m)}
										<tr>
											<th scope="row">{REMOVAL_LABELS[m]}</th>
											<td>{percent(modes.without[m].pairs_lost)}</td>
											<td>{percent(modes.without[m].pairs_lost_to_kept)}</td>
											<td>{count(modes.without[m].stations_cut_off)}</td>
										</tr>
									{/each}
								</tbody>
							</table>
							<p class="hint">
								Most places are bus stops, which go when the buses go; the third column leaves out
								the places that lose their only service. A station is cut off if it reaches nothing;
								no walk to a stop nearby is assumed unless the timetable names it.
							</p>
							<p class="hint apart">
								Of the quickest journeys, by mode ridden: {usesText(modes.uses)}.
								{percent(modes.multimodal)} ride more than one mode, and {percent(
									modes.bus_then_rail
								)} of those with a train start on a bus.
							</p>
							<span class="caps">Where journeys change mode most</span>
							<ol class="rows">
								{#each modes.interchanges.slice(0, 5) as row, i (row.place_name)}
									<li class="row">
										<span class="n">{i + 1}</span>
										<span class="what">
											{row.place_name}<small>{row.canton}, mostly {row.main_pair}</small>
										</span>
										<span class="value">{percent(row.share)}</span>
									</li>
								{/each}
							</ol>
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
							{giniList}.
						</p>
					</section>

					<section class="sect">
						<span class="caps">Cantons, lowest median first</span>
						<table class="cantons">
							<thead>
								<tr>
									<th scope="col">Canton</th>
									<th scope="col">Median R(60)</th>
									{#if change}<th scope="col">Change</th>{/if}
									<th scope="col">Under {floor}</th>
									<th scope="col">Pairs in {tau}</th>
								</tr>
							</thead>
							<tbody>
								{#each cantons as row (row.canton)}
									<tr>
										<th scope="row">{row.canton}</th>
										<td>{count(row.median_r60)}</td>
										{#if change}<td>{row.delta === null ? '–' : signed(row.delta)}</td>{/if}
										<td>{percent(row.share_under_floor)}</td>
										<td>{percent(row.pairs)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
						<p class="hint">
							“Under {floor}” is the share of the canton's stations that reach fewer than {floor}
							places within 60 minutes.
						</p>
					</section>

					<section class="sect">
						<span class="caps">
							Most reach in 60 min, {DAY_LABELS[baseDay]} from {baseTime}
						</span>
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
					public transport, where a station group is one place. {DAY_LABELS[day]}{grid
						? ` ${formatDate(grid.days[day])}`
						: data
							? ` ${formatDate(data.index.date)}`
							: ''}, six departures five minutes apart from {time}{disturbed
						? `, ${disturbed}`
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
					{:else if current}
						<span>{hexagons.stations[cell]} stations</span>
						<span>
							{measure === 'r' ? 'reach' : 'reached from'}
							{count(shown?.[`${measure}30`][cell] ?? 0)}
							·
							{count(shown?.[`${measure}60`][cell] ?? 0)}
							·
							{count(shown?.[`${measure}90`][cell] ?? 0)}
							{measure === 'r' ? 'places' : 'stations'} in 30 · 60 · 90 min
							{#if change && before}
								<br />change in {tau} min: {signed(Math.round(current[cell]! - before[cell]!))}
							{/if}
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
	.to-municipalities {
		display: block;
		margin-bottom: 12px;
		font-size: 12px;
		color: var(--ink2);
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
	.hint.apart {
		margin-bottom: 18px;
	}
	caption.caps {
		display: table-caption;
		text-align: left;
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
	.below {
		margin-top: 8px;
	}
	.profile {
		margin-top: 10px;
	}
	.profile caption {
		margin-bottom: 4px;
		text-align: left;
	}
	.profile td.quiet {
		color: var(--ink3);
		font-style: italic;
	}
	.late {
		margin: 8px 0 0;
		padding: 0;
		list-style: none;
		font-size: 12px;
		line-height: 1.45;
		color: var(--ink2);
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
