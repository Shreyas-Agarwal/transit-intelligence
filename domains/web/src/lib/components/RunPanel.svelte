<script lang="ts">
	import { onMount } from 'svelte';

	import DateField from '#lib/components/DateField.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { city, ensureCity } from '#lib/city.svelte.ts';
	import { isPublished, published } from '#lib/data/api.ts';
	import { clock, loadTimetables, weekday, type TimetableInfo } from '#lib/data/comparison.ts';
	import { formatDate } from '#lib/data/dates.ts';
	import { dateLabel, defaultDate } from '#lib/data/published.ts';
	import {
		advance,
		DAY_SECONDS,
		loadDay,
		nextTime,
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
	import { MODES, modeSlot } from '#lib/map/weights.ts';

	let { map }: { map: NetworkMap } = $props();

	const SPEEDS = [1, 10, 60, 300];
	const HOURS = Array.from({ length: 13 }, (_, i) => String(i * 2).padStart(2, '0'));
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
	let tally: { slot: string; count: number }[] = $state.raw([]);
	let cardElement: HTMLDivElement;
	let pin: ReturnType<NetworkMap['pin']> | undefined;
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
		const pinned = map.pin(cardElement);
		pin = pinned;
		// Starts by itself unless the system asks for less motion.
		playing = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		ensureCity()
			.then((chosen) => Promise.all([loadTimetables(), published(chosen.id)]))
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
			pinned.remove();
			void map.follow(null);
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
		loadDay(city.id, date)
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

	// Held by trip, so the card follows its vehicle as others start and finish.
	// `drawn` is not reactive, so this is read only when the pointer moves to another.
	let drawn: Vehicle[] = [];
	const followed = $derived(hovered === null ? null : (drawn[hovered]?.trip ?? null));

	// Vehicles go to the map directly, not through component state (ADR 0013).
	$effect(() => {
		drawn = day ? vehiclesAt(day, trips, time) : [];
		running = drawn.length;
		const counts: Record<string, number> = {};
		for (const v of drawn) {
			const slot = modeSlot(day!.lines[v.line]!.mode);
			counts[slot] = (counts[slot] ?? 0) + 1;
		}
		tally = [...MODES, 'other']
			.filter((slot) => modes.some((m) => modeSlot(m) === slot))
			.map((slot) => ({ slot, count: counts[slot] ?? 0 }))
			.sort((a, b) => b.count - a.count);
		const ringed = followed;
		layer?.set(
			drawn.map((v) => ({
				lon: v.lon,
				lat: v.lat,
				mode: day!.lines[v.line]!.mode,
				label: day!.lines[v.line]!.line,
				followed: v.trip === ringed
			})),
			line !== null
		);
	});
	const most = $derived(Math.max(1, ...tally.map((t) => t.count)));

	$effect(() => void map.follow(day && followed !== null ? tracks(day, [followed]) : null));

	const card = $derived.by(() => {
		if (!day || followed === null) return null;
		const vehicle = positionOf(day, followed, time);
		if (!vehicle) return null;
		const trip = day.trips[followed]!;
		return {
			line: day.lines[vehicle.line]!,
			headsign: trip.headsign,
			next: day.stations[vehicle.next]!.name,
			at: clock(nextTime(trip, time, vehicle.standing)),
			standing: vehicle.standing,
			lon: vehicle.lon,
			lat: vehicle.lat
		};
	});
	$effect(() => {
		if (card) pin?.move(card.lon, card.lat);
	});

	function play() {
		if (!playing && time >= DAY_SECONDS) time = 0;
		playing = !playing;
	}
</script>

{#snippet shape(slot: string)}
	<svg width="14" height="14" aria-hidden="true">
		<path d={SHAPES[slot as keyof typeof SHAPES] ?? SHAPES.tram} />
	</svg>
{/snippet}

<section class="sect" aria-label="Which vehicles">
	<div class="field-group">
		<span class="caps">Date</span>
		{#if fixed}
			<select class="box" aria-label="Date" bind:value={date}>
				{#each dates as d (d)}
					<option value={d}>{dateLabel(d, labels)}</option>
				{/each}
			</select>
			<p>Curated dates from the published timetables.</p>
		{:else}
			<div class="date">
				<DateField
					label="Running"
					value={date}
					min={range.min}
					max={range.max}
					onChange={(value) => (date = value)}
				/>
			</div>
			<p>{date ? weekday(date) : ''}</p>
		{/if}
	</div>
	<div class="field-group">
		<span class="caps">Mode</span>
		<Segmented
			label="Mode"
			options={[
				{ value: 'all', label: 'All' },
				...modes.map((m) => ({ value: m, label: capital(m) }))
			]}
			value={mode}
			onChange={(value) => {
				mode = value;
				line = null;
			}}
		/>
	</div>
	<label class="field-group">
		<span class="caps">Line</span>
		<select class="box" bind:value={line}>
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
</section>

<section class="sect" aria-label="Vehicles running">
	{#if error}
		<strong role="alert">{error.replace(/\d{4}-\d{2}-\d{2}/g, formatDate)}</strong>
	{:else if !day}
		<p role="status">Loading the day…</p>
	{:else}
		<div class="total">
			<strong>{running.toLocaleString('en')}</strong>
			<span>vehicles running<br />at {timeOfDay(time).slice(0, 5)}</span>
		</div>
		<ul>
			{#each tally as row (row.slot)}
				<li>
					{@render shape(row.slot)}
					<span class="mode">{capital(row.slot)}</span>
					<span class="track" aria-hidden="true">
						<span style:width="{(100 * row.count) / most}%"></span>
					</span>
					<span class="count">{row.count.toLocaleString('en')}</span>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<!-- Placed on the map: beside its vehicle. -->
<div class="card" bind:this={cardElement} hidden={!card}>
	{#if card}
		<div class="title">
			<span>{card.line.line} · {capital(card.line.mode)}</span>
			<span>{timeOfDay(time).slice(0, 5)}</span>
		</div>
		{#if card.headsign}<div>to {card.headsign}</div>{/if}
		<div class="next">
			{card.standing ? `At ${card.next}, leaves` : `Next: ${card.next}`}
			{card.at}
		</div>
	{/if}
</div>

<!-- Placed by the page, across the foot of the map. -->
<section class="player" aria-label="Clock">
	<button type="button" class="play" onclick={play} disabled={!day}>
		<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
			<path d={playing ? 'M2 0h5v18H2zM11 0h5v18h-5z' : 'M3 0l13 9-13 9z'} />
		</svg>
		<span class="hidden">{playing ? 'Pause' : 'Play'}</span>
	</button>
	<output>{timeOfDay(time)}</output>
	<div class="timeline">
		<input
			type="range"
			min="0"
			max={DAY_SECONDS}
			step="30"
			aria-label="Time of day"
			aria-valuetext={timeOfDay(time)}
			style:--done="{(100 * time) / DAY_SECONDS}%"
			bind:value={time}
		/>
		<div class="hours" aria-hidden="true">
			{#each [...HOURS] as hour (hour)}<span>{hour}</span>{/each}
		</div>
	</div>
	<div class="speed">
		<Segmented
			label="Speed"
			options={SPEEDS.map((s) => ({ value: s, label: `${s}×` }))}
			value={speed}
			height={32}
			onChange={(value) => (speed = value)}
		/>
	</div>
</section>

<style>
	p {
		margin: 6px 0 0;
		font-size: 12px;
		color: var(--ink3);
	}
	.field-group {
		display: block;
	}
	.date {
		max-width: 180px;
	}
	.total {
		display: flex;
		align-items: flex-end;
		gap: 10px;
	}
	.total strong {
		font-size: 56px;
		font-weight: 500;
		letter-spacing: -0.04em;
		line-height: 1;
	}
	.total span {
		font-size: 14px;
		line-height: 1.25;
		color: var(--ink2);
	}
	ul {
		list-style: none;
		margin: 14px 0 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		gap: 12px;
		min-height: 34px;
		border-top: 1px solid var(--hair);
		font-size: 14px;
	}
	li svg {
		flex-shrink: 0;
		fill: var(--ink);
	}
	.mode {
		min-width: 44px;
	}
	.track {
		flex: 1;
		height: 6px;
		background: var(--band);
	}
	.track span {
		display: block;
		height: 6px;
		background: var(--ink);
	}
	.count {
		min-width: 34px;
		text-align: right;
		font-weight: 500;
	}
	.card {
		width: 214px;
		box-sizing: border-box;
		padding: 10px 12px;
		background: var(--paper);
		border: 1px solid var(--ink);
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink2);
		pointer-events: none;
	}
	.card[hidden] {
		display: none;
	}
	.title {
		display: flex;
		justify-content: space-between;
		gap: 8px;
		font-weight: 600;
		color: var(--ink);
	}
	.next {
		margin-top: 6px;
		padding-top: 6px;
		border-top: 1px solid var(--hair);
	}
	.player {
		position: absolute;
		left: 404px;
		right: 24px;
		bottom: 40px;
		display: flex;
		align-items: center;
		gap: 20px;
		box-sizing: border-box;
		min-height: 84px;
		padding: 12px 20px;
		background: var(--paper);
		border: 1px solid var(--ink);
		z-index: 2;
	}
	.play {
		flex-shrink: 0;
		display: grid;
		place-content: center;
		width: 44px;
		height: 44px;
		border: 0;
		background: var(--ink);
		fill: var(--on-ink);
		cursor: pointer;
	}
	.hidden {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
	}
	output {
		min-width: 128px;
		font-size: 30px;
		font-weight: 500;
		letter-spacing: -0.02em;
	}
	.timeline {
		flex: 1;
		min-width: 0;
	}
	input {
		appearance: none;
		display: block;
		width: 100%;
		height: 20px;
		margin: 0;
		background: transparent;
		cursor: pointer;
	}
	input::-webkit-slider-runnable-track {
		height: 2px;
		background: linear-gradient(to right, var(--ink) var(--done), var(--hair) var(--done));
	}
	input::-webkit-slider-thumb {
		appearance: none;
		width: 10px;
		height: 10px;
		margin-top: -4px;
		background: var(--ink);
	}
	input::-moz-range-track {
		height: 2px;
		background: var(--hair);
	}
	input::-moz-range-progress {
		height: 2px;
		background: var(--ink);
	}
	input::-moz-range-thumb {
		width: 10px;
		height: 10px;
		border: 0;
		border-radius: 0;
		background: var(--ink);
	}
	/* Twelve steps of two hours, each number centred on its tick. */
	.hours {
		display: flex;
		justify-content: space-between;
		font-size: 10px;
		color: var(--ink3);
	}
	.hours span {
		width: 14px;
		text-align: center;
	}
	.speed {
		width: 200px;
		flex-shrink: 0;
	}
	@media (max-width: 1100px) {
		.player {
			flex-wrap: wrap;
			gap: 10px 16px;
		}
		.timeline {
			flex-basis: 100%;
			order: 1;
		}
	}
	/* The map is above the rail here; the player sits on the map's foot. */
	@media (max-width: 800px) {
		.player {
			left: 12px;
			right: 12px;
			bottom: auto;
			top: calc(65dvh - 46px);
			transform: translateY(-100%);
		}
	}
</style>
