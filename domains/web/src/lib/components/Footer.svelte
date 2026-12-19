<script lang="ts">
	import { formatDate } from '#lib/data/dates.ts';
	import { city } from '#lib/city.svelte.ts';
	import { factsFor } from '#lib/facts.ts';

	const facts = $derived(factsFor(city.id));
	const snapshot = $derived(formatDate(facts.snapshot));
</script>

<footer style="border-top:2px solid var(--ink)">
	<div
		style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box;display:flex;justify-content:space-between;align-items:flex-start;gap:32px 48px;flex-wrap:wrap;padding-top:32px;padding-bottom:40px"
	>
		<div style="flex:1 1 320px;min-width:0">
			<div style="display:flex;align-items:center;gap:14px">
				<svg width="30" height="14" viewBox="0 0 30 14" aria-hidden="true">
					<circle
						cx="6.5"
						cy="7"
						r="4.75"
						fill="var(--paper)"
						stroke="var(--ink)"
						stroke-width="1.6"
					/><path d="M11.5 7H19" stroke="var(--ink)" stroke-width="1.6" /><circle
						cx="23.5"
						cy="7"
						r="5.5"
						fill="var(--accent)"
					/>
				</svg>
				<span style="font-size:18px;font-weight:600;letter-spacing:-.02em">
					Transit Intelligence
				</span>
			</div>
			<p style="margin:16px 0 0;max-width:420px;font-size:15px;line-height:1.55;color:var(--ink2)">
				Operational analytics for public transport. Built in the open.
			</p>
			<p style="margin:12px 0 0;max-width:420px;font-size:13px;line-height:1.55;color:var(--ink3)">
				Timetable data: <a class="lnk" href="https://opentransportdata.swiss">
					opentransportdata.swiss
				</a>. Water and borders ©
				<a class="lnk" href="https://www.openstreetmap.org/copyright">
					OpenStreetMap contributors
				</a>,
				<a class="lnk" href="https://opendatacommons.org/licenses/odbl/1-0/">ODbL</a>.
			</p>
		</div>
		<div style="display:flex;gap:12px 40px;flex-wrap:wrap;font-size:15px;font-weight:500">
			<a class="lnk" href="https://github.com/Shreyas-Agarwal/transit-intelligence">GitHub ↗</a>
			<a class="lnk" href="https://agarwal.systems">agarwal.systems ↗</a>
		</div>
	</div>
	<div
		style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box;display:flex;justify-content:space-between;gap:8px 32px;flex-wrap:wrap;padding-top:16px;padding-bottom:24px;border-top:1px solid var(--hair);font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
	>
		<span>A project by Shreyas Agarwal</span>
		<span>{city.name || 'Zürich'} · Snapshot {snapshot} · Contract v{facts.contract_version}</span>
	</div>
</footer>
