<script lang="ts">
	import { onMount } from 'svelte';

	import DateField from '#lib/components/DateField.svelte';
	import { isPublished, published, type PublishedPair } from '#lib/data/api.ts';
	import {
		buildDiff,
		clock,
		defaultDates,
		loadComparison,
		loadTimetables,
		STATUS_LABELS,
		STATUS_MARKS,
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
	// One choice at a time. "All" leaves out times, which move on most lines at a
	// timetable change and would bury the rest.
	const ROUTE_CHANGES: Status[] = ['removed', 'added', 'route_changed'];
	const CHOICES = ['all', ...ROUTE_CHANGES, 'schedule_changed'] as const;
	let choice: (typeof CHOICES)[number] = $state('all');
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
		Promise.all([loadTimetables(), published()])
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
		loadComparison(request)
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

	function choose(next: (typeof CHOICES)[number]) {
		choice = next;
		selected = null;
	}

	const count = (of: (typeof CHOICES)[number]) =>
		(of === 'all' ? ROUTE_CHANGES : [of]).reduce((sum, s) => sum + (counts.get(s) ?? 0), 0);

	const names = (ids: number[]) => ids.map((i) => result?.stations[i]?.name ?? '').sort();

	function brief(line: ComparedLine): string {
		if (line.status === 'added') return `${line.new.trips} trips`;
		if (line.status === 'removed') return `${line.old.trips} trips`;
		return `${line.old.trips} → ${line.new.trips} trips`;
	}
</script>

<aside class="panel" aria-label="Timetable comparison">
	{#if fixed}
		<label class="pair">
			<span class="caps">Comparison</span>
			<select onchange={(event) => show(event.currentTarget.selectedIndex)}>
				{#each pairs as pair (pair.file)}
					<option>{pairLabel(pair)}</option>
				{/each}
			</select>
			<span class="faint">Curated dates from the published timetables.</span>
		</label>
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
					<span class="faint">{date ? weekday(date) : ''}</span>
				</div>
			{/each}
		</div>
		<details>
			<summary>Published timetable</summary>
			<label class="row">
				<span class="caps">Before</span>
				<select bind:value={oldTimetable}>
					<option value="">Newest for the date</option>
					{#each timetables as t (t.version)}
						<option value={t.version}>{formatDate(t.version)}</option>
					{/each}
				</select>
			</label>
			<label class="row">
				<span class="caps">After</span>
				<select bind:value={newTimetable}>
					<option value="">Newest for the date</option>
					{#each timetables as t (t.version)}
						<option value={t.version}>{formatDate(t.version)}</option>
					{/each}
				</select>
			</label>
		</details>
	{/if}
	{#if oldDate && newDate && weekday(oldDate) !== weekday(newDate)}
		<p role="note">
			<strong>{weekday(oldDate)} against {weekday(newDate)}.</strong> Each weekday has its own service,
			so most differences here are normal. Pick the same weekday to see what really changed.
		</p>
	{/if}

	<label class="row">
		<span class="caps">Mode</span>
		<select bind:value={mode}>
			<option value="all">All</option>
			{#each modes as m (m)}
				<option value={m}>{m[0]?.toUpperCase()}{m.slice(1)}</option>
			{/each}
		</select>
	</label>

	<div class="chips" role="group" aria-label="Which lines">
		{#each CHOICES as option (option)}
			<button
				type="button"
				class="chip"
				aria-pressed={choice === option}
				onclick={() => choose(option)}
			>
				{#if option !== 'all'}
					<span class="mark {option}" aria-hidden="true">{STATUS_MARKS[option]}</span>
				{/if}
				{option === 'all' ? 'All route changes' : STATUS_LABELS[option]}
				<span class="faint">{count(option)}</span>
			</button>
		{/each}
	</div>

	{#if error}
		<p role="alert">
			<strong>No comparison.</strong>
			{error.replace(/\d{4}-\d{2}-\d{2}/g, formatDate)}
		</p>
	{:else if loading}
		<p role="status">Comparing…</p>
	{:else if result}
		<p class="faint" aria-live="polite">
			{result.old.trips.toLocaleString('en')} → {result.new.trips.toLocaleString('en')} trips a day ·
			{counts.get('unchanged') ?? 0} lines unchanged
		</p>
		<p class="faint">
			{result.old.timetable === result.new.timetable
				? `Both days are read from the timetable published ${formatDate(result.old.timetable)}.`
				: `Timetables published ${formatDate(result.old.timetable)} and ${formatDate(result.new.timetable)}.`}
		</p>
	{/if}

	{#if chosen}
		<section class="detail">
			<div class="row">
				<strong>{chosen.mode} {chosen.line}</strong>
				<button type="button" class="chip" onclick={() => (selected = null)}>Show all</button>
			</div>
			<span class="faint">{chosen.operator ?? 'Unknown operator'}</span>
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
			<span class="faint">
				{chosen.runs_removed} trips no longer run as before, {chosen.runs_added} are new or altered.
			</span>
			{#each [['Stops gained', chosen.stations_gained], ['Stops lost', chosen.stations_lost]] as const as [title, ids] (title)}
				{#if ids.length && chosen.status !== 'added' && chosen.status !== 'removed'}
					<span class="caps">{title} ({ids.length})</span>
					<span>{names(ids).join(' · ')}</span>
				{/if}
			{/each}
		</section>
	{/if}

	<ul>
		{#each lines as line (line.id)}
			<li>
				<button
					type="button"
					class="line"
					aria-pressed={selected === line.id}
					onclick={() => (selected = selected === line.id ? null : line.id)}
				>
					<span class="mark {line.status}" title={STATUS_LABELS[line.status]}>
						{STATUS_MARKS[line.status]}
					</span>
					<span><strong>{line.line}</strong> <span class="faint">{line.mode}</span></span>
					<span class="faint">{brief(line)}</span>
				</button>
			</li>
		{/each}
	</ul>
</aside>

<style>
	.panel {
		position: absolute;
		top: 68px;
		left: 16px;
		bottom: 16px;
		width: min(390px, calc(100% - 32px));
		box-sizing: border-box;
		display: flex;
		flex-direction: column;
		gap: 10px;
		overflow-y: auto;
		background: var(--plate);
		border: 1px solid var(--ink);
		padding: 12px;
		font-size: 14px;
	}
	p {
		margin: 0;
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
	.dates {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 10px;
	}
	.dates > div {
		min-width: 0;
		display: grid;
		gap: 2px;
	}
	.pair {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 2px;
	}
	.pair select {
		width: 100%;
		font-size: 13px;
	}
	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
		min-height: 28px;
	}
	select,
	.chip {
		border: 1px solid var(--hair);
		background: var(--plate);
		color: var(--ink);
		font: inherit;
		min-height: 28px;
	}
	select,
	.chip,
	summary {
		cursor: pointer;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 0 8px;
	}
	.chip[aria-pressed='true'] {
		border-color: var(--ink);
	}
	.chip[aria-pressed='true'] {
		background: var(--band);
		font-weight: 600;
	}
	/* Filled badges: a yellow glyph on a pale ground would be hard to read. */
	.mark {
		display: inline-block;
		width: 16px;
		height: 16px;
		line-height: 16px;
		text-align: center;
		font-weight: 700;
	}
	.added {
		background: var(--diff-added);
		color: #0a0a0a;
	}
	.removed {
		background: var(--diff-removed);
		color: #fff;
	}
	.route_changed,
	.schedule_changed {
		background: var(--diff-changed);
		color: #0a0a0a;
	}
	.unchanged {
		color: var(--ink3);
	}
	.detail {
		display: grid;
		gap: 4px;
		border-top: 1px solid var(--ink);
		border-bottom: 1px solid var(--ink);
		padding: 8px 0;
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
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		flex-shrink: 0;
	}
	.line {
		display: grid;
		grid-template-columns: 16px 1fr auto;
		gap: 8px;
		width: 100%;
		padding: 5px 4px;
		border: 0;
		border-bottom: 1px solid var(--hair);
		background: transparent;
		color: var(--ink);
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.line:hover,
	.line[aria-pressed='true'] {
		background: var(--band);
	}
</style>
