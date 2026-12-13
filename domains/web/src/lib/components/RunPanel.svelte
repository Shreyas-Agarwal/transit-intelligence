<script lang="ts">
	import { onMount } from 'svelte';

	import DateField from '#lib/components/DateField.svelte';
	import { isPublished, published } from '#lib/data/api.ts';
	import { loadTimetables, type TimetableInfo } from '#lib/data/comparison.ts';
	import { formatDate } from '#lib/data/dates.ts';
	import { dateLabel, defaultDate } from '#lib/data/published.ts';
	import {
		advance,
		DAY_SECONDS,
		loadDay,
		positionOf,
		REGULAR_SHARE,
		regularStops,
		selectTrips,
		timeOfDay,
		tracks,
		vehiclesAt,
		type Day,
		type Vehicle
	} from '#lib/data/vehicles.ts';
	import type { NetworkMap } from '#lib/map/NetworkMap.ts';
	import type { VehicleLayer } from '#lib/map/VehicleLayer.ts';

	let { map }: { map: NetworkMap } = $props();

	const SPEEDS = [1, 10, 60, 300, 900];
	const SHAPES = {
		rail: 'M3 3h8v8H3z',
		tram: 'M7 3a4 4 0 1 0 0.01 0z',
		bus: 'M7 1.8 12.2 7 7 12.2 1.8 7z',
		ferry: 'M7 1.8 11.8 10.6H2.2z',
		funicular: 'M1.8 4.6h10.4v4.8H1.8z'
	};

	let timetables: TimetableInfo[] = $state.raw([]);
	let date = $state('');
	let day = $state.raw<Day | null>(null);
	// The public site offers only the dates it was published with.
	const fixed = isPublished();
	let dates: string[] = $state.raw([]);
	let labels: Record<string, string> = $state.raw({});
	let mode = $state('all');
	let line: number | null = $state(null);
	let time = $state(8 * 3600);
	let playing = $state(false);
	let speed = $state(60);
	let hovered: number | null = $state(null);
	let running = $state(0);
	let error = $state('');
	let layer = $state.raw<VehicleLayer | null>(null);

	const selection = $derived({ mode, line });
	const trips = $derived(day ? selectTrips(day, selection) : []);
	const modes = $derived([...new Set(day?.lines.map((l) => l.mode) ?? [])].sort());
	const range = $derived({
		min: timetables.map((t) => t.first_date).sort()[0],
		max: timetables
			.map((t) => t.last_date)
			.sort()
			.at(-1)
	});
	// Numbers repeat between towns, so those are told apart by operator.
	const choices = $derived.by(() => {
		const all = (day?.lines ?? []).map((l, index) => ({ ...l, index }));
		const shared = (l: (typeof all)[number]) =>
			all.some((o) => o !== l && o.mode === l.mode && o.line === l.line);
		return modes
			.filter((m) => mode === 'all' || m === mode)
			.map((m) => ({
				mode: m,
				lines: all
					.filter((l) => l.mode === m)
					.sort((a, b) => a.line.localeCompare(b.line, 'en', { numeric: true }))
					.map((l) => ({
						index: l.index,
						label: shared(l) ? `${l.line} (${l.operator ?? 'unknown operator'})` : l.line
					}))
			}));
	});

	const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
	const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

	onMount(() => {
		const drawing = map.vehicles((index) => (hovered = index));
		layer = drawing;
		// Starts by itself unless the system asks for less motion.
		playing = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		Promise.all([loadTimetables(), published()])
			.then(([found, index]) => {
				const newest = found[0];
				if (!newest) throw new Error('There are no timetables to run yet.');
				timetables = found;
				const today = new Date().toLocaleDateString('en-CA');
				if (index) {
					const first = defaultDate(index.dates, today);
					if (!first) throw new Error('No days have been published yet.');
					({ dates, labels } = index);
					date = first;
					return;
				}
				date = today < newest.last_date ? today : newest.last_date;
			})
			.catch((e: unknown) => (error = message(e)));

		let previous = performance.now();
		let frame = requestAnimationFrame(function tick(now) {
			if (playing && day) {
				time = advance(time, now - previous, speed);
				if (time >= DAY_SECONDS) playing = false;
			}
			previous = now;
			frame = requestAnimationFrame(tick);
		});
		return () => {
			cancelAnimationFrame(frame);
			drawing.destroy();
			void map.showTracks(null);
		};
	});

	// A slower, older answer must not overwrite a newer one.
	let latest = 0;
	$effect(() => {
		if (!date) return;
		const ticket = ++latest;
		day = null;
		line = null;
		error = '';
		loadDay(date)
			.then((loaded) => {
				if (ticket === latest) day = loaded;
			})
			.catch((e: unknown) => {
				if (ticket === latest) error = message(e);
			});
	});

	$effect(() => {
		if (!day) return void map.showTracks([]);
		// A picked line: its regular route strong, the rest of where it goes faint.
		if (line === null) void map.showTracks(tracks(day, trips));
		else {
			const route = tracks(day, trips, REGULAR_SHARE);
			void map.showTracks(tracks(day, trips), route, regularStops(day, trips));
		}
	});

	// Vehicles go to the map directly, not through component state (ADR 0013).
	let drawn: Vehicle[] = [];
	$effect(() => {
		drawn = day ? vehiclesAt(day, trips, time) : [];
		running = drawn.length;
		layer?.set(
			drawn.map((v) => ({
				lon: v.lon,
				lat: v.lat,
				mode: day!.lines[v.line]!.mode,
				label: day!.lines[v.line]!.line
			})),
			line !== null
		);
	});

	// Held by trip, so the card follows its vehicle as others start and finish.
	// `drawn` is not reactive, so this is read only when the pointer moves to another.
	const followed = $derived(hovered === null ? null : (drawn[hovered]?.trip ?? null));
	const card = $derived.by(() => {
		if (!day || followed === null) return null;
		const vehicle = positionOf(day, followed, time);
		if (!vehicle) return null;
		const trip = day.trips[followed]!;
		return {
			line: day.lines[vehicle.line]!,
			headsign: trip.headsign,
			next: day.stations[vehicle.next]!.name,
			standing: vehicle.standing
		};
	});

	function play() {
		if (!playing && time >= DAY_SECONDS) time = 0;
		playing = !playing;
	}
</script>

<div class="dock">
	{#if card}
		<div class="plate card">
			<strong>
				{capital(card.line.mode)}
				{card.line.line}{card.headsign ? ` to ${card.headsign}` : ''}
			</strong>
			<span>{card.standing ? 'At' : 'Next:'} {card.next}</span>
			<span class="faint">{card.line.operator ?? ''}</span>
		</div>
	{/if}

	<section class="plate panel" aria-label="Scheduled vehicles">
		<div class="row">
			<button type="button" class="control play" onclick={play} disabled={!day}>
				{playing ? 'Pause' : 'Play'}
			</button>
			<output class="time">{timeOfDay(time)}</output>
			<input
				class="slider"
				type="range"
				min="0"
				max={DAY_SECONDS}
				step="30"
				aria-label="Time of day"
				aria-valuetext={timeOfDay(time)}
				bind:value={time}
			/>
			<label>
				<span class="caps">Speed</span>
				<select class="control" bind:value={speed}>
					{#each SPEEDS as s (s)}
						<option value={s}>{s}×</option>
					{/each}
				</select>
			</label>
		</div>
		<div class="row">
			<label class="date">
				<span class="caps">Date</span>
				{#if fixed}
					<select class="control" bind:value={date}>
						{#each dates as d (d)}
							<option value={d}>{dateLabel(d, labels)}</option>
						{/each}
					</select>
				{:else}
					<DateField
						label="Running"
						value={date}
						min={range.min}
						max={range.max}
						onChange={(value) => (date = value)}
					/>
				{/if}
			</label>
			<label>
				<span class="caps">Mode</span>
				<select class="control" bind:value={mode} onchange={() => (line = null)}>
					<option value="all">All</option>
					{#each modes as m (m)}
						<option value={m}>{capital(m)}</option>
					{/each}
				</select>
			</label>
			<label>
				<span class="caps">Line</span>
				<select class="control line" bind:value={line}>
					<option value={null}>All lines</option>
					{#each choices as group (group.mode)}
						<optgroup label={capital(group.mode)}>
							{#each group.lines as choice (choice.index)}
								<option value={choice.index}>{choice.label}</option>
							{/each}
						</optgroup>
					{/each}
				</select>
			</label>
			{#if fixed}
				<span class="faint">Curated dates from the published timetables.</span>
			{/if}
			<span class="faint" aria-live="off">
				{#if error}
					<strong role="alert">{error.replace(/\d{4}-\d{2}-\d{2}/g, formatDate)}</strong>
				{:else if !day}
					Loading the day…
				{:else}
					{running.toLocaleString('en')} vehicles running
				{/if}
			</span>
			{#each Object.entries(SHAPES) as [slot, shape] (slot)}
				{#if modes.includes(slot)}
					<span class="key">
						<svg width="14" height="14" aria-hidden="true">
							<path d={shape} style="fill: var(--m-{slot})" />
						</svg>
						{capital(slot)}
					</span>
				{/if}
			{/each}
			<a class="lnk faint" href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a>
		</div>
	</section>
</div>

<style>
	.dock {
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
	.plate {
		background: var(--plate);
		border: 1px solid var(--ink);
		padding: 8px 12px;
		font-size: 14px;
		pointer-events: auto;
	}
	.card {
		display: grid;
		gap: 2px;
	}
	.panel {
		display: grid;
		gap: 8px;
		width: 100%;
		max-width: 980px;
		box-sizing: border-box;
	}
	.row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 18px;
	}
	label,
	.key {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.caps {
		font-size: 12px;
		letter-spacing: 0.12em;
		text-transform: uppercase;
		font-weight: 500;
		color: var(--ink3);
	}
	.faint {
		color: var(--ink3);
	}
	.control {
		border: 1px solid var(--hair);
		background: var(--plate);
		color: var(--ink);
		font: inherit;
		min-height: 30px;
		cursor: pointer;
	}
	.play {
		min-width: 72px;
		border-color: var(--ink);
		font-weight: 600;
	}
	.time {
		font-size: 22px;
		font-weight: 600;
		min-width: 92px;
	}
	.slider {
		flex: 1;
		min-width: 160px;
		accent-color: var(--ink);
		cursor: pointer;
	}
	.date {
		max-width: 100%;
	}
	.date select {
		max-width: 300px;
	}
	.line {
		max-width: 220px;
	}
</style>
