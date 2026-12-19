<script lang="ts">
	import type { FeatureCollection } from 'geojson';
	import { onMount, untrack } from 'svelte';

	import Bars from '#lib/components/Bars.svelte';
	import Header from '#lib/components/Header.svelte';
	import PageIntro from '#lib/components/PageIntro.svelte';
	import ProfileMap from '#lib/components/ProfileMap.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { formatDate } from '#lib/data/dates.ts';
	import { city, ensureCity } from '#lib/city.svelte.ts';
	import { loadNetwork, type DelayData, type Network } from '#lib/data/network.ts';
	import { startDelays } from '#lib/delays/client.ts';
	import { clock, departureIndex, next } from '#lib/delays/departures.ts';
	import { ranked, shown, type Measure } from '#lib/delays/profiles.ts';
	import {
		lateByStation,
		timeline,
		type HeldUp,
		type Level,
		type Summary
	} from '#lib/delays/summary.ts';
	import {
		NO_DELAY,
		type DelayDrawing,
		type DelayLayer,
		type DelayLine
	} from '#lib/map/DelayLayer.ts';
	import '#lib/map/map.css';
	import { NetworkMap } from '#lib/map/NetworkMap.ts';

	const TABS = [
		{ value: 'try', label: 'Try it' },
		{ value: 'profiles', label: 'Profiles' }
	] as const;
	const DELAYS = [3, 5, 8, 10, 15, 20, 30].map((m) => ({ value: m, label: String(m) }));
	const HOURS = ['7', '11', '17', '20'].map((h) => ({
		value: h,
		label: `${h.padStart(2, '0')}:00`
	}));
	const MEASURES: { value: Measure; label: string }[] = [
		{ value: 'source', label: 'Starts here' },
		{ value: 'sink', label: 'Lands here' },
		{ value: 'perDeparture', label: 'Per departure' }
	];
	const LISTED: Record<Measure, string> = {
		source: 'Minutes passed to other trips, per hold here',
		sink: 'Share of all lateness passed on',
		perDeparture: 'Minutes landing, per departure'
	};
	/** A case worth opening on: it holds up many others. */
	const EXAMPLE = { line: '9', headsign: 'Hirzenbach', station: 'Zürich, Paradeplatz', hour: 7 };
	const SHOWN = 4;
	const LEVELS: { level: Level; name: string; meaning: string }[] = [
		{ level: 0, name: 'Primary', meaning: 'the held vehicle’s own later trip' },
		{ level: 1, name: 'Secondary', meaning: 'held up by the held trip' },
		{ level: 2, name: 'Tertiary', meaning: 'held up by a secondary delay' },
		{ level: 3, name: 'Further on', meaning: 'held up by a tertiary delay or later' }
	];
	/** Longer links are express rail, which would cross the whole map. */
	const LOCAL_KM = 1.3;

	let container: HTMLDivElement;
	let tab = $state<(typeof TABS)[number]['value']>('try');

	let network: Network | undefined = $state.raw();
	let data: DelayData | undefined = $state.raw();
	let layer: DelayLayer | undefined = $state.raw();
	let context: FeatureCollection | undefined = $state.raw();
	let simulation: ReturnType<typeof startDelays> | undefined;
	let ready = $state(false);
	let error = $state('');

	// Try it: what is held.
	let line = $state('');
	let stop = $state(-1);
	let call = $state(-1);
	let minutes = $state(8);
	let result = $state.raw<Summary | null>(null);
	let all = $state(false);
	/** The moment shown; `null` is the whole cascade. */
	let time = $state<number | null>(null);
	let playing = $state(false);

	// Profiles.
	let hour = $state('7');
	let measure = $state<Measure>('sink');

	const fail = (e: unknown) => (error = e instanceof Error ? e.message : String(e));
	const count = (n: number) => n.toLocaleString('en');
	// A station is named after its place: "Zürich, Paradeplatz" reads "Paradeplatz" in Zürich.
	const shortName = (name: string) => {
		const place = `${city.name},`;
		return city.name && name.startsWith(place) ? name.slice(place.length).trimStart() : name;
	};
	const stationName = (station: number) =>
		shortName(data?.stations[station]?.name ?? 'Unnamed station');
	const weekday = (date: string) =>
		new Date(date).toLocaleDateString('en-GB', { weekday: 'long', timeZone: 'UTC' });

	const index = $derived(
		data &&
			departureIndex(
				data.calls,
				data.station,
				data.trips,
				data.stations.map((s) => s.inside)
			)
	);
	const stops = $derived(
		(index?.stops(line) ?? [])
			.map((station) => ({ station, name: stationName(station) }))
			.sort((a, b) => a.name.localeCompare(b.name, 'de'))
	);
	const departures = $derived(index?.departures(line, stop) ?? []);
	const due = $derived(call >= 0 ? (data?.calls.departure[call] ?? 0) : 0);

	/** Holds the line at `station`, or at a stop it has, at the next departure. */
	function choose(id: string, station: number, at = due) {
		if (!index) return;
		const found = index.stops(id);
		const where = found.includes(station) ? station : found[0];
		if (where === undefined) return;
		const departure = next(index.departures(id, where), at);
		line = id;
		stop = where;
		call = departure?.call ?? -1;
	}

	function pick(station: number) {
		if (!index) return;
		if (index.departures(line, station).length) return choose(line, station);
		const departure = next(index.at(station), due);
		if (departure) choose(index.lineOf(departure.call), station, departure.time);
	}

	function start(found: DelayData) {
		const index = departureIndex(
			found.calls,
			found.station,
			found.trips,
			found.stations.map((s) => s.inside)
		);
		const example = index.lines.find(
			(l) => l.line === EXAMPLE.line && l.headsign.includes(EXAMPLE.headsign)
		);
		const first = example ?? index.lines[0];
		if (!first) return;
		const wanted = found.stations.findIndex((s) => s.name === EXAMPLE.station);
		const stations = index.stops(first.id);
		const where = stations.includes(wanted) ? wanted : stations[0]!;
		// 07:17, so that the page opens on the case its first design showed.
		const departure = next(index.departures(first.id, where), EXAMPLE.hour * 3600 + 17 * 60);
		line = first.id;
		stop = where;
		call = departure?.call ?? -1;
	}

	let latest = 0;
	$effect(() => {
		const held = call;
		const delayS = minutes * 60;
		const loaded = ready;
		const ticket = ++latest;
		untrack(() => {
			result = null;
			time = null;
			playing = false;
			all = false;
		});
		if (!loaded || held < 0) return;
		simulation
			?.ask({ type: 'run', held, delayS })
			.then((found) => {
				if (ticket === latest) result = found;
			})
			.catch(fail);
	});

	const end = $derived(Math.max(result?.until ?? due, due));
	const now = $derived(time ?? end);
	const slots = $derived(result ? timeline(result.arrivals, due, end) : []);
	const busiest = $derived(Math.max(0, ...slots.map((s) => s.trips)));

	$effect(() => {
		if (!playing) return;
		const timer = setInterval(() => {
			const following = Math.min((time ?? due) + 60, end);
			time = following;
			if (following >= end) playing = false;
		}, 250);
		return () => clearInterval(timer);
	});

	function play() {
		if (playing) return void (playing = false);
		if (time === null || time >= end) time = due;
		playing = true;
	}

	const base = $derived.by(() =>
		(network?.edges ?? [])
			.filter((e) => {
				const [from, to] = [e.coordinates[0]!, e.coordinates.at(-1)!];
				return Math.hypot((from[0] - to[0]) * 75, (from[1] - to[1]) * 111) < LOCAL_KM;
			})
			.map((e) => e.coordinates)
	);
	const pickable = $derived.by(() => {
		if (!data || !index) return [];
		return data.stations.flatMap((s, station) =>
			index.at(station).length ? [{ station, lon: s.lon, lat: s.lat }] : []
		);
	});

	/** The calls of each trip, in order. */
	const tripCalls = $derived.by(() => {
		const found: number[][] = [];
		data?.calls.trip.forEach((trip, call) => (found[trip] ??= []).push(call));
		return found;
	});
	const groups = $derived(
		LEVELS.map((group) => {
			const trips = result?.trips.filter((t) => t.level === group.level) ?? [];
			const numbers = [...new Set(trips.map((t) => data!.trips.line[t.trip]!))];
			return {
				...group,
				trips,
				lines: numbers.sort((a, b) => a.localeCompare(b, 'de', { numeric: true }))
			};
		}).filter((group) => group.trips.length)
	);
	const hidden = $derived(groups.some((g) => g.trips.length > SHOWN));
	const reason = (held: HeldUp) => {
		const by = held.behind >= 0 ? `line ${data!.trips.line[held.behind]}` : 'a vehicle';
		return held.queued ? `queued behind ${by}` : `waited for ${by} to clear the platform`;
	};

	const drawing = $derived.by((): DelayDrawing => {
		if (!data) return NO_DELAY;
		const at = (station: number) => data!.stations[station]!;
		const network = { ...NO_DELAY, base, stations: pickable };
		if (call < 0) return network;
		const held = at(data.station[call]!);
		const totals = result ? [...lateByStation(result.arrivals, now)] : [];
		const circles = totals
			.filter(([, seconds]) => seconds >= 60)
			.sort((a, b) => b[1] - a[1])
			.map(([station, seconds]) => ({
				station,
				lon: at(station).lon,
				lat: at(station).lat,
				minutes: seconds / 60
			}));
		/** One line per stretch and level, drawn in one direction so that shifts agree. */
		const lines = (stretches: { from: number; to: number; level: Level }[]) => {
			const found: Record<string, DelayLine> = {};
			for (const { from, to, level } of stretches) {
				// A shift is to one side of the line's direction, so direction follows
				// the compass: neighbouring stretches then shift the same way.
				const east = (at(to).lon - at(from).lon) * 0.68 + (at(to).lat - at(from).lat) * 0.35;
				const [a, b] = east > 0 ? [from, to] : [to, from];
				found[`${a}:${b}:${level}`] = {
					level,
					coordinates: [
						[at(a).lon, at(a).lat],
						[at(b).lon, at(b).lat]
					]
				};
			}
			return Object.values(found);
		};
		const affected: [number, Level][] = result
			? [
					[data.calls.trip[call]!, 0],
					...result.trips
						.filter((t) => t.from <= now)
						.map((t): [number, Level] => [t.trip, t.level])
				]
			: [];
		const routes = affected.flatMap(([trip, level]) => {
			const calls = tripCalls[trip] ?? [];
			return calls.slice(1).map((c, i) => ({
				from: data!.station[calls[i]!]!,
				to: data!.station[c]!,
				level
			}));
		});
		return {
			...network,
			late: lines((result?.stretches ?? []).filter((s) => s.at <= now)),
			routes: lines(routes),
			circles,
			held,
			labels: [
				{ ...held, name: `${shortName(held.name)}: held ${minutes} min` },
				...circles
					.filter((c) => c.station !== data!.station[call])
					.slice(0, 9)
					.map((c) => ({ ...c, name: `${stationName(c.station)} +${Math.round(c.minutes)} min` }))
			]
		};
	});
	$effect(() => layer?.draw(drawing));

	// Each new cascade is brought into view once, not at every moment of its playing.
	$effect(() => {
		const found = result;
		const held = untrack(() => (call >= 0 ? data?.stations[data.station[call]!] : undefined));
		if (!found || !layer || !held) return;
		const places = untrack(() => found.arrivals.map((a) => data!.stations[a.station]!));
		layer.focus([held, ...places]);
	});

	const profiles = $derived(data?.profiles);
	const rows = $derived(profiles?.places[hour] ?? []);
	const departuresAt = $derived(new Map(rows.map((r) => [r[0], r[1]])));
	const mapped = (by: Measure) =>
		ranked(rows, by).map((r) => ({
			name: stationName(r.station),
			lon: data!.stations[r.station]!.lon,
			lat: data!.stations[r.station]!.lat,
			value: r.value
		}));
	const lines = $derived(base as [number, number][][]);
	const share = (delayS: number) => {
		const found = profiles?.duration.find((d) => d.delay_s === delayS);
		return found ? `${Math.round(found.share_reaching_nobody * 100)}%` : '–';
	};

	onMount(() => {
		// `/delays?view=profiles` opens the second tab.
		if (new URLSearchParams(location.search).get('view') === 'profiles') tab = 'profiles';
		let gone = false;
		let map: NetworkMap | undefined;
		let opened: Network | undefined;
		simulation = startDelays();
		fetch('/context/context.geojson')
			.then(async (response) => {
				if (response.ok) context = (await response.json()) as FeatureCollection;
			})
			.catch(fail);
		ensureCity()
			.then((chosen) => loadNetwork(chosen.id))
			.then(async (found) => {
				opened = found;
				const extra = await found.delays();
				if (gone) return found.close();
				map = new NetworkMap(container, found.meta.region, () => {});
				layer = map.delays(pick);
				network = found;
				data = extra;
				start(extra);
				const { calls, station, nextTrip, assumptions } = extra;
				await simulation?.ask({ type: 'load', calls, station, nextTrip, assumptions });
				ready = true;
			})
			.catch(fail);
		return () => {
			gone = true;
			layer?.destroy();
			map?.destroy();
			simulation?.close();
			void opened?.close();
		};
	});
</script>

<svelte:head><title>Delays — Transit Intelligence</title></svelte:head>

{#snippet figure(value: string, text: string)}
	<div class="figure">
		<strong>{value}</strong>
		<span>{text}</span>
	</div>
{/snippet}

{#snippet swatch(level: Level)}
	<svg width="28" height="8" aria-hidden="true" class="swatch level{level}">
		<path d="M2 4H26" />
	</svg>
{/snippet}

{#snippet credit()}
	<p class="credit">
		<a class="lnk" href="https://www.openstreetmap.org/copyright">
			Water and borders © OpenStreetMap contributors
		</a>
		·
		<a class="lnk" href="https://opentransportdata.swiss">
			Timetable data opentransportdata.swiss
		</a>
	</p>
{/snippet}

<div class="page">
	<Header compact current="delays" />
	<main>
		<aside class="rail" aria-label="Delays">
			<PageIntro path="/delays" />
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
				{#if tab === 'try'}
					<section class="sect">
						<span class="caps">
							Hold this trip{#if data}
								· {weekday(data.date)} {formatDate(data.date)}{/if}
						</span>
						<div class="choices">
							<select
								class="box"
								aria-label="Line and direction"
								value={line}
								onchange={(e) => choose(e.currentTarget.value, stop)}
							>
								{#each index?.lines ?? [] as option (option.id)}
									<option value={option.id}>
										Line {option.line} to {shortName(option.headsign)}
									</option>
								{/each}
							</select>
							<select
								class="box"
								aria-label="Stop"
								value={stop}
								onchange={(e) => choose(line, Number(e.currentTarget.value))}
							>
								{#each stops as option (option.station)}
									<option value={option.station}>at {option.name}</option>
								{/each}
							</select>
							<select
								class="box"
								aria-label="Departure"
								value={call}
								onchange={(e) => (call = Number(e.currentTarget.value))}
							>
								{#each departures as option (option.call)}
									<option value={option.call}>due out {clock(option.time)}</option>
								{/each}
							</select>
						</div>
						<p class="hint">Or click a station on the map.</p>
						<div class="field-group spaced">
							<span class="caps">For how many minutes</span>
							<Segmented
								label="Minutes held"
								options={DELAYS}
								value={minutes}
								onChange={(v) => (minutes = v)}
							/>
						</div>
					</section>

					{#if result}
						<section class="sect figures" aria-live="polite">
							{@render figure(count(result.trips.length), 'other trips run 1 min or more late')}
							{@render figure(
								`${Math.round(result.totalSeconds / 60)} min`,
								'their worst delays, added up'
							)}
							{@render figure(
								result.until === null ? '–' : clock(result.until),
								'until the last of them is still late'
							)}
						</section>
						<section class="sect">
							<span class="caps">Trips held up</span>
							{#each groups as group (group.level)}
								<div class="group">
									<h3>
										{@render swatch(group.level)}
										{group.name} · {group.trips.length}
										{group.trips.length === 1 ? 'trip' : 'trips'}
									</h3>
									<p class="hint">{group.meaning}</p>
									<p class="chips" aria-label="Lines">
										{#each group.lines as number (number)}
											<span class="chip level{group.level}">{number}</span>
										{/each}
									</p>
									<ol class="rows">
										{#each all ? group.trips : group.trips.slice(0, SHOWN) as held (held.trip)}
											<li>
												<span class="n">{data!.trips.line[held.trip]}</span>
												<span class="what">
													<span>to {shortName(data!.trips.headsign[held.trip]!)}</span>
													<small>
														{reason(held)} · from {clock(held.from)} at {stationName(held.station)}
													</small>
												</span>
												<span class="value">
													+{Math.round(held.worstSeconds / 60)}<small>min</small>
												</span>
											</li>
										{/each}
									</ol>
								</div>
							{:else}
								<p class="hint">No other trip runs late: the delay stays with this one.</p>
							{/each}
							{#if hidden}
								<button type="button" class="quiet" onclick={() => (all = !all)}>
									{all ? 'Show fewer' : `Show all ${result.trips.length}`}
								</button>
							{/if}
							{#if profiles}
								<p class="hint">
									Most holds spread little: at {String(profiles.duration_hour).padStart(2, '0')}:00, {share(
										profiles.reference_s
									)} of {profiles.reference_s / 60} minute holds make no other trip late.
								</p>
							{/if}
						</section>
					{:else if !error && data}
						<p class="sect" role="status">Working out who is held up…</p>
					{/if}
				{:else if profiles}
					<section class="sect">
						<div class="field-group">
							<span class="caps">Weekday hour</span>
							<Segmented label="Hour" options={HOURS} value={hour} onChange={(v) => (hour = v)} />
						</div>
						<div class="field-group">
							<span class="caps">Rank by</span>
							<Segmented
								label="Rank by"
								options={MEASURES}
								value={measure}
								onChange={(v) => (measure = v)}
							/>
						</div>
					</section>
					<section class="sect">
						<span class="caps">{LISTED[measure]} · {profiles.reference_s / 60} min holds</span>
						<ol class="rows">
							{#each ranked(rows, measure).slice(0, 10) as place, i (place.station)}
								<li>
									<span class="n">{i + 1}</span>
									<span class="what">
										<span>{stationName(place.station)}</span>
										<small>{departuresAt.get(place.station)} departures in the hour</small>
									</span>
									<span class="value">
										{shown(place.value, measure)}{#if measure !== 'sink'}<small>min</small>{/if}
									</span>
								</li>
							{/each}
						</ol>
					</section>
					<section class="sect figures">
						{@render figure(
							share(profiles.reference_s),
							`of ${profiles.reference_s / 60} minute holds at ${String(profiles.duration_hour).padStart(2, '0')}:00 make no other trip late`
						)}
						{@render figure(share(480), 'at 8 minutes')}
						{@render figure(
							`${Math.round(profiles.cases / 1000)}k`,
							'held trips simulated over the day'
						)}
					</section>
				{/if}
			</div>

			<footer>
				<span>
					{#if tab === 'try'}
						The timetable with one vehicle held: not a real disruption. No track layout, signals,
						controllers or passengers. Vehicles on the same stretch cannot pass one another.
					{:else if data}
						Each case holds one trip at one stop on {weekday(data.date)}
						{formatDate(data.date)}. Busy places rank high partly because more passes through them.
						Compare places; do not read the minutes as a forecast.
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
			<!-- The map stays alive behind the profiles, so that coming back is instant. -->
			<div class="live" class:hidden={tab !== 'try'}>
				<div class="view">
					<div class="map" bind:this={container}></div>
					<div class="legend plate">
						<span class="key">
							<svg width="14" height="14" aria-hidden="true">
								<rect width="14" height="14" style="fill: var(--ink)" />
								<path d="M5 3v8M9 3v8" style="stroke: var(--paper)" stroke-width="2" />
							</svg>
							Held here
						</span>
						{#each LEVELS as { level, name } (level)}
							<span class="key">{@render swatch(level)} {level ? name : 'Held trip'}</span>
						{/each}
						<span class="key">Thick: run late · thin: rest of the route</span>
						<span class="key">
							<svg width="36" height="16" aria-hidden="true" class="rings">
								<circle cx="6" cy="8" r="4" />
								<circle cx="25" cy="8" r="7" />
							</svg>
							Lateness arriving there, all trips added
						</span>
					</div>
					{@render credit()}
				</div>
				<div class="player">
					<div class="transport">
						<button type="button" class="quiet play" onclick={play} disabled={!result?.until}>
							{playing ? '❚❚ Pause' : '▶ Play'}
						</button>
						<span class="time">{call < 0 ? '–' : clock(now)}</span>
						<span class="caption">
							Other trips running 1 min or more late, every 5 minutes (most: {busiest})
						</span>
					</div>
					<div class="strip">
						{#each slots as slot (slot.at)}
							<span class="slot">
								<span class="stack" class:ahead={slot.at > now}>
									{#each slot.levels as n, level (level)}
										{#if n}
											<span
												class="bar level{level}"
												style:height="{(44 * n) / Math.max(1, busiest)}px"
											></span>
										{/if}
									{/each}
								</span>
								<small>{clock(slot.at)}</small>
							</span>
						{/each}
					</div>
					<input
						type="range"
						aria-label="Moment shown"
						min={due}
						max={end}
						step="60"
						value={now}
						disabled={!result?.until}
						oninput={(e) => {
							playing = false;
							time = Number(e.currentTarget.value);
						}}
					/>
				</div>
			</div>

			{#if tab === 'profiles' && profiles && data}
				<div class="profiles">
					<div class="maps">
						<ProfileMap
							title="Delays that start here"
							note="Lateness passed to other trips, per hold. Bigger: more."
							places={mapped('source')}
							{lines}
							{context}
						/>
						<ProfileMap
							title={measure === 'perDeparture'
								? 'Lateness landing, per departure'
								: 'Lateness that lands here'}
							note={measure === 'perDeparture'
								? 'What arrives, for the traffic the stop has. Bigger: more.'
								: 'Added up over every hold in the hour. Bigger: more.'}
							places={mapped(measure === 'perDeparture' ? 'perDeparture' : 'sink')}
							{lines}
							{context}
						/>
					</div>
					<section class="chart">
						<h2>How long the delay is</h2>
						<p>
							Lateness passed to other trips per hold, in minutes ({String(
								profiles.duration_hour
							).padStart(2, '0')}:00). Under each bar: the delay, and other trips made late.
						</p>
						<Bars
							label="Lateness passed on, by length of delay"
							bars={profiles.duration.map((d) => ({
								key: `${d.delay_s / 60} min · ${d.trips_hit.toFixed(1)} trips`,
								value: d.passed_on_min,
								top: d.passed_on_min.toFixed(0),
								strong: true
							}))}
						/>
					</section>
					<div class="pair">
						<section class="chart narrow">
							<h2>Where along the trip</h2>
							<p>Trams, {profiles.reference_s / 60} min: other trips made late.</p>
							<Bars
								label="Other trips made late, by where the tram is held"
								width={312}
								height={220}
								bars={(
									[
										['start', 'First third'],
										['middle', 'Middle'],
										['end', 'Last third']
									] as const
								).map(([third, key]) => ({
									key,
									value: profiles.position[third],
									top: profiles.position[third].toFixed(1),
									strong: true
								}))}
							/>
						</section>
						<section class="chart wide">
							<h2>What time of day</h2>
							<p>All modes, {profiles.reference_s / 60} min: other trips made late, by hour.</p>
							<Bars
								label="Other trips made late, by hour"
								width={552}
								height={220}
								bars={profiles.time.map(([at, hit]) => ({
									key: String(at).padStart(2, '0'),
									value: hit,
									top: [7, 12, 17, 22].includes(at) || at === Number(hour) ? hit.toFixed(1) : '',
									strong: at === Number(hour)
								}))}
							/>
						</section>
					</div>
					{@render credit()}
				</div>
			{/if}

			{#if error}
				<div class="plate notice" role="alert">
					<strong>The delays could not be shown.</strong>
					<span>{error}</span>
				</div>
			{:else if !ready}
				<div class="plate notice" role="status">Loading the timetable…</div>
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
	footer {
		display: grid;
		gap: 4px;
		padding: 12px 24px 14px;
		border-top: 1px solid var(--ink);
		font-size: 11px;
		line-height: 1.5;
		color: var(--ink3);
	}
	.choices {
		display: grid;
		gap: 8px;
	}
	.spaced {
		margin-top: 14px;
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
		display: flex;
		align-items: center;
		gap: 12px;
		padding: 7px 8px;
		border-bottom: 1px solid var(--hair);
	}
	.n {
		width: 22px;
		font-size: 12px;
		font-weight: 600;
	}
	.what {
		flex: 1;
		min-width: 0;
		font-size: 14px;
		font-weight: 500;
	}
	.what small,
	.value small {
		font-size: 11px;
		font-weight: 400;
		color: var(--ink3);
	}
	.what small {
		display: block;
	}
	.value {
		white-space: nowrap;
		font-size: 18px;
	}
	.value small {
		margin-left: 4px;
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
	.quiet:disabled {
		opacity: 0.4;
		cursor: default;
	}
	.stage {
		position: relative;
		flex: 1;
		min-width: 0;
		min-height: 0;
	}
	.live {
		position: absolute;
		inset: 0;
		display: flex;
		flex-direction: column;
	}
	.live.hidden {
		visibility: hidden;
	}
	.view {
		position: relative;
		flex: 1;
		min-height: 0;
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
	.rings circle {
		fill: none;
		stroke: var(--ink);
		stroke-width: 1;
	}
	.level0 {
		--level: var(--ink);
	}
	.level1 {
		--level: var(--delay1);
	}
	.level2 {
		--level: var(--delay2);
	}
	.level3 {
		--level: var(--delay3);
	}
	.swatch {
		flex-shrink: 0;
	}
	.swatch path {
		stroke: var(--level);
		stroke-width: 4;
		stroke-linecap: round;
	}
	.swatch.level2 path {
		stroke-dasharray: 7 5;
		stroke-linecap: butt;
	}
	.swatch.level3 path {
		stroke-dasharray: 0.1 7;
	}
	.group {
		margin-top: 14px;
	}
	.group h3 {
		display: flex;
		align-items: center;
		gap: 8px;
		margin: 0;
		font-size: 14px;
		font-weight: 600;
	}
	.group .hint {
		margin-top: 2px;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
		margin: 6px 0 0;
	}
	.chip {
		min-width: 18px;
		padding: 1px 5px;
		border: 2px solid var(--level);
		font-size: 12px;
		font-weight: 600;
		text-align: center;
	}
	.chip.level2 {
		border-style: dashed;
	}
	.chip.level3 {
		border-style: dotted;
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
	/* The profiles scroll, so their credit follows the charts. */
	.profiles > .credit {
		position: static;
		padding: 12px 24px;
		border-top: 1px solid var(--ink);
	}
	.player {
		display: grid;
		gap: 6px;
		padding: 12px 24px;
		border-top: 1px solid var(--ink);
	}
	.transport {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px;
	}
	.play {
		min-width: 84px;
		margin: 0;
	}
	.time {
		font-size: 22px;
		font-weight: 300;
	}
	.caption {
		margin-left: auto;
		font-size: 13px;
		color: var(--ink2);
	}
	.strip {
		display: flex;
		align-items: flex-end;
		gap: 2px;
		min-height: 60px;
	}
	.slot {
		flex: 1 1 0;
		min-width: 0;
		display: grid;
		gap: 2px;
		overflow: hidden;
		font-size: 11px;
		color: var(--ink3);
		white-space: nowrap;
	}
	.stack {
		display: flex;
		flex-direction: column-reverse;
		gap: 1px;
	}
	.stack.ahead {
		opacity: 0.25;
	}
	.bar {
		display: block;
		background: var(--level);
	}
	.bar.level2 {
		background: repeating-linear-gradient(90deg, var(--level) 0 8px, var(--paper) 8px 11px);
	}
	.bar.level3 {
		background: radial-gradient(var(--paper) 1.5px, transparent 2px) 0 0 / 7px 7px var(--level);
	}
	input[type='range'] {
		width: 100%;
		margin: 0;
		accent-color: var(--ink);
	}
	.profiles {
		position: absolute;
		inset: 0;
		overflow-y: auto;
		background: var(--paper);
	}
	.maps,
	.pair {
		display: flex;
		flex-wrap: wrap;
	}
	.maps > :global(figure + figure) {
		border-left: 1px solid var(--ink);
	}
	.chart {
		padding: 16px 24px;
		border-top: 1px solid var(--ink);
	}
	.chart h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 600;
	}
	.chart p {
		margin: 0;
		font-size: 12px;
		color: var(--ink2);
	}
	.narrow {
		flex: 1 1 280px;
		border-right: 1px solid var(--hair);
	}
	.wide {
		flex: 2 1 420px;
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
			height: 80dvh;
		}
	}
</style>
