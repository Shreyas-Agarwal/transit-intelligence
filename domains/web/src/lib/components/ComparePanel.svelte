<script lang="ts">
	import { onMount } from 'svelte';

	import { city, ensureCity } from '#lib/city.svelte.ts';
	import DateField from '#lib/components/DateField.svelte';
	import Segmented from '#lib/components/Segmented.svelte';
	import { isPublished, published, type PublishedPair } from '#lib/data/api.ts';
	import {
		buildDiff,
		clock,
		defaultDates,
		loadComparison,
		loadTimetables,
		STATUS_LABELS,
		STATUSES,
		visibleLines,
		weekday,
		type ComparedLine,
		type Comparison,
		type Diff,
		type Status,
		type TimetableInfo
	} from '#lib/data/comparison.ts';
	import { formatDate } from '#lib/data/dates.ts';
	import { pairLabel } from '#lib/data/published.ts';

	let { onDraw }: { onDraw: (diff: Diff | null) => void } = $props();

	let timetables: TimetableInfo[] = $state.raw([]);
	let oldDate = $state('');
	let newDate = $state('');
	let oldTimetable = $state('');
	let newTimetable = $state('');
	// The public site offers only the pairs it was published with.
	const fixed = isPublished();
	let pairs: PublishedPair[] = $state.raw([]);
	let mode = $state('all');
	let selected: string | null = $state(null);
	// One choice at a time, picked from the counters. "All" leaves out times, which
	// move on most lines at a timetable change and would bury the rest.
	const ROUTE_CHANGES: Status[] = ['removed', 'added', 'route_changed'];
	const COUNTERS: Status[] = ['added', 'removed', 'route_changed', 'schedule_changed'];
	let choice: Status | 'all' = $state('all');
	let result = $state.raw<Comparison | null>(null);
	let loading = $state(true);
	let error = $state('');

	const statuses = $derived(new Set<Status>(choice === 'all' ? ROUTE_CHANGES : [choice]));
	const view = $derived({ mode, statuses, selected });
	const lines = $derived(result ? visibleLines(result, view) : []);
	const modes = $derived([...new Set(result?.lines.map((l) => l.mode) ?? [])].sort());
	const counts = $derived.by(() => {
		const inMode = result?.lines.filter((l) => mode === 'all' || l.mode === mode) ?? [];
		return new Map(STATUSES.map((s) => [s, inMode.filter((l) => l.status === s).length]));
	});
	const chosen = $derived(lines.find((l) => l.id === selected) ?? null);
	const range = $derived({
		min: timetables.map((t) => t.first_date).sort()[0],
		max: timetables
			.map((t) => t.last_date)
			.sort()
			.at(-1)
	});

	const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

	onMount(() => {
		ensureCity()
			.then((chosen) => Promise.all([loadTimetables(), published(chosen.id)]))
			.then(([found, index]) => {
				const newest = found[0];
				if (!newest) throw new Error('There are no timetables to compare yet.');
				timetables = found;
				if (index) {
					if (!index.pairs.length) throw new Error('No comparisons have been published yet.');
					pairs = index.pairs;
					show(0);
					return;
				}
				const today = new Date().toLocaleDateString('en-CA');
				({ old: oldDate, new: newDate } = defaultDates(today, newest.last_date));
			})
			.catch((e: unknown) => {
				error = message(e);
				loading = false;
			});
		return () => onDraw(null);
	});

	// A slower, older answer must not overwrite a newer one.
	let latest = 0;
	$effect(() => {
		const request = { old: oldDate, new: newDate, oldTimetable, newTimetable };
		if (!request.old || !request.new) return;
		const ticket = ++latest;
		loading = true;
		loadComparison(city.id, request)
			.then((answer) => {
				if (ticket !== latest) return;
				result = answer;
				error = '';
				loading = false;
			})
			.catch((e: unknown) => {
				if (ticket !== latest) return;
				result = null;
				error = message(e);
				loading = false;
			});
	});

	$effect(() => onDraw(result ? buildDiff(result, view) : null));

	function show(position: number) {
		const pair = pairs[position]!;
		oldDate = pair.old;
		newDate = pair.new;
		oldTimetable = pair.old_timetable ?? '';
		newTimetable = pair.new_timetable ?? '';
		selected = null;
	}

	// A second click on the picked counter goes back to all route changes.
	function choose(next: Status) {
		choice = choice === next ? 'all' : next;
		selected = null;
	}

	const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);

	const names = (ids: number[]) => ids.map((i) => result?.stations[i]?.name ?? '').sort();

	function brief(line: ComparedLine): string {
		if (line.status === 'added') return `${line.new.trips} trips`;
		if (line.status === 'removed') return `${line.old.trips} trips`;
		return `${line.old.trips} → ${line.new.trips} trips`;
	}
</script>

{#snippet swatch(status: Status, length: number)}
	<svg class="swatch {status}" width={length} height="12" aria-hidden="true">
		<path d="M0 6H{length}" />
	</svg>
{/snippet}

<section class="sect" aria-label="Which days">
	{#if fixed}
		<label class="field-group">
			<span class="caps">Comparison</span>
			<select class="box pair" onchange={(event) => show(event.currentTarget.selectedIndex)}>
				{#each pairs as pair (pair.file)}
					<option>{pairLabel(pair)}</option>
				{/each}
			</select>
		</label>
		<p class="small">Curated dates from the published timetables.</p>
	{:else}
		<div class="dates">
			{#each [['Before', 'old'], ['After', 'new']] as const as [label, side] (side)}
				{@const date = side === 'old' ? oldDate : newDate}
				<div>
					<span class="caps">{label}</span>
					<DateField
						{label}
						value={date}
						min={range.min}
						max={range.max}
						onChange={(value) => {
							if (side === 'old') oldDate = value;
							else newDate = value;
						}}
					/>
					<span class="small">{date ? weekday(date) : ''}</span>
				</div>
			{/each}
		</div>
	{/if}
	{#if result && !loading}
		{@const read =
			result.old.timetable === result.new.timetable
				? `Both days read from the timetable published ${formatDate(result.old.timetable)}`
				: `Timetables published ${formatDate(result.old.timetable)} and ${formatDate(result.new.timetable)}`}
		{#if fixed}
			<p class="small">{read}.</p>
		{:else}
			<details>
				<summary>{read}</summary>
				{#each [['Before', 'old'], ['After', 'new']] as const as [label, side] (side)}
					<label class="field-group">
						<span class="caps">{label} read from</span>
						<select
							class="box"
							value={side === 'old' ? oldTimetable : newTimetable}
							onchange={(event) => {
								if (side === 'old') oldTimetable = event.currentTarget.value;
								else newTimetable = event.currentTarget.value;
							}}
						>
							<option value="">Newest for the date</option>
							{#each timetables as t (t.version)}
								<option value={t.version}>{formatDate(t.version)}</option>
							{/each}
						</select>
					</label>
				{/each}
			</details>
		{/if}
	{/if}
	{#if oldDate && newDate && weekday(oldDate) !== weekday(newDate)}
		<p class="small" role="note">
			<strong>{weekday(oldDate)} against {weekday(newDate)}.</strong> Each weekday has its own service,
			so most differences here are normal. Pick the same weekday to see what really changed.
		</p>
	{/if}
</section>

<section class="sect" aria-label="What changed">
	<div class="field-group">
		<span class="caps">Mode</span>
		<Segmented
			label="Mode"
			options={[
				{ value: 'all', label: 'All' },
				...modes.map((m) => ({ value: m, label: capital(m) }))
			]}
			value={mode}
			onChange={(value) => (mode = value)}
		/>
	</div>
	<div class="counters" role="group" aria-label="Which lines">
		{#each COUNTERS as status (status)}
			<button type="button" aria-pressed={choice === status} onclick={() => choose(status)}>
				<span>{STATUS_LABELS[status]}</span>
				<span class="figure">
					<strong>{counts.get(status) ?? 0}</strong>
					{@render swatch(status, 40)}
				</span>
			</button>
		{/each}
	</div>
	{#if error}
		<p role="alert">
			<strong>No comparison.</strong>
			{error.replace(/\d{4}-\d{2}-\d{2}/g, formatDate)}
		</p>
	{:else if loading}
		<p class="small" role="status">Comparing…</p>
	{:else if result}
		<p class="small" aria-live="polite">
			{result.old.trips.toLocaleString('en')} → {result.new.trips.toLocaleString('en')} trips a day ·
			{counts.get('unchanged') ?? 0} lines unchanged
		</p>
	{/if}
</section>

<section class="sect list" aria-label="Lines">
	<div class="head">
		<span class="caps">Lines</span>
		<span class="note">
			{choice === 'all' ? 'All route changes' : STATUS_LABELS[choice]} · {lines.length}
		</span>
	</div>
	<div class="scroll">
		{#if chosen}
			<div class="detail">
				<div class="head">
					<strong>{capital(chosen.mode)} {chosen.line}</strong>
					<button type="button" class="all" onclick={() => (selected = null)}>Show all</button>
				</div>
				<span class="note">{chosen.operator ?? 'Unknown operator'}</span>
				<table>
					<thead>
						<tr><th></th><th>Before</th><th>After</th></tr>
					</thead>
					<tbody>
						<tr><th>Trips</th><td>{chosen.old.trips}</td><td>{chosen.new.trips}</td></tr>
						<tr>
							<th>First</th>
							<td>{clock(chosen.old.first_departure)}</td>
							<td>{clock(chosen.new.first_departure)}</td>
						</tr>
						<tr>
							<th>Last</th>
							<td>{clock(chosen.old.last_departure)}</td>
							<td>{clock(chosen.new.last_departure)}</td>
						</tr>
						<tr>
							<th title="Trips that leave the regular route">Off route</th>
							<td>{chosen.old.off_route}</td>
							<td>{chosen.new.off_route}</td>
						</tr>
					</tbody>
				</table>
				<span class="note">
					{chosen.runs_removed} trips no longer run as before, {chosen.runs_added} are new or altered.
				</span>
				{#each [['Stops gained', chosen.stations_gained], ['Stops lost', chosen.stations_lost]] as const as [title, ids] (title)}
					{#if ids.length && chosen.status !== 'added' && chosen.status !== 'removed'}
						<span class="caps">{title} ({ids.length})</span>
						<span>{names(ids).join(' · ')}</span>
					{/if}
				{/each}
			</div>
		{/if}
		<ul>
			{#each lines as line (line.id)}
				<li>
					<button
						type="button"
						aria-pressed={selected === line.id}
						onclick={() => (selected = selected === line.id ? null : line.id)}
					>
						{@render swatch(line.status, 28)}
						<span class="hidden">{STATUS_LABELS[line.status]}</span>
						<strong>{line.line}</strong>
						<span>{line.mode}</span>
						<span class="trips">{brief(line)}</span>
					</button>
				</li>
			{/each}
		</ul>
	</div>
</section>

<style>
	/* The longest labels need the room. */
	select.pair {
		padding: 0 26px 0 8px;
		font-size: 12.5px;
		letter-spacing: -0.01em;
	}
	p {
		margin: 12px 0 0;
	}
	.small {
		font-size: 13px;
		color: var(--ink2);
	}
	.note {
		font-size: 12px;
		color: var(--ink3);
	}
	.dates {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 12px;
	}
	.dates > div {
		min-width: 0;
		display: grid;
		gap: 6px;
		align-content: start;
	}
	.dates .small {
		font-size: 12px;
		color: var(--ink3);
	}
	details {
		margin-top: 12px;
	}
	summary {
		font-size: 13px;
		color: var(--ink2);
		cursor: pointer;
	}
	details label {
		display: block;
		margin-top: 10px;
	}
	.counters {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 8px;
		margin-top: 12px;
	}
	button {
		border: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.counters button {
		padding: 10px 12px;
		border: 1px solid var(--hair);
		font-size: 13px;
		font-weight: 500;
		color: var(--ink2);
	}
	/* A heavier frame, not only a tint. */
	.counters button[aria-pressed='true'] {
		border-color: var(--ink);
		box-shadow: inset 0 0 0 1px var(--ink);
		background: var(--band);
	}
	.figure {
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		margin-top: 8px;
	}
	.figure strong {
		font-size: 26px;
		font-weight: 500;
		letter-spacing: -0.02em;
		line-height: 1;
		color: var(--ink);
	}
	/* The same strokes as on the map. */
	.swatch {
		flex-shrink: 0;
		stroke: var(--ink);
	}
	.added {
		stroke-width: 4;
	}
	.removed {
		stroke-width: 2;
		stroke-dasharray: 6 3;
	}
	.route_changed {
		stroke: var(--accent);
		stroke-width: 2.5;
	}
	.schedule_changed {
		stroke: var(--accent);
		stroke-width: 1.5;
		stroke-dasharray: 2 2;
	}
	.unchanged {
		stroke: var(--w1);
		stroke-width: 1;
	}
	.list {
		display: flex;
		flex: 1 0 240px;
		flex-direction: column;
		min-height: 0;
	}
	.head {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		gap: 12px;
	}
	.scroll {
		flex: 1;
		min-height: 0;
		margin-top: 8px;
		overflow-y: auto;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li button {
		display: flex;
		align-items: center;
		gap: 12px;
		width: 100%;
		min-height: 32px;
		padding: 0;
		border-top: 1px solid var(--hair);
		font-size: 14px;
	}
	li button strong {
		min-width: 34px;
		font-weight: 600;
	}
	li button span {
		color: var(--ink2);
	}
	li button .trips {
		margin-left: auto;
		white-space: nowrap;
	}
	li button:hover,
	li button[aria-pressed='true'] {
		background: var(--band);
	}
	.hidden {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
	}
	.detail {
		display: grid;
		gap: 4px;
		margin-bottom: 10px;
		padding: 10px 12px;
		border: 1px solid var(--ink);
		font-size: 13px;
	}
	.all {
		padding: 0;
		font-size: 12px;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	table {
		border-collapse: collapse;
		text-align: left;
	}
	th {
		font-weight: 500;
		color: var(--ink3);
	}
	td,
	th {
		padding: 1px 16px 1px 0;
	}
</style>
