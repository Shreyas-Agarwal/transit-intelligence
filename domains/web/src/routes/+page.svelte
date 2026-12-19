<script lang="ts">
	import { formatDate } from '#lib/data/dates.ts';
	import { onMount } from 'svelte';

	import Finding from '#lib/components/Finding.svelte';
	import Footer from '#lib/components/Footer.svelte';
	import Header from '#lib/components/Header.svelte';
	import HeroNetwork from '#lib/components/HeroNetwork.svelte';
	import { city } from '#lib/city.svelte.ts';
	import { factsFor } from '#lib/facts.ts';

	const facts = $derived(factsFor(city.id));
	const snapshot = $derived(formatDate(facts.snapshot));
	const count = (n: number) => n.toLocaleString('en');
	const repo = 'https://github.com/Shreyas-Agarwal/transit-intelligence/blob/main/docs';
	const weak = $derived(facts.weak_points);
	const holds = $derived(facts.holds);
	const holdHour = $derived(holds ? `${String(holds.hour).padStart(2, '0')}:00` : '');

	let hero: HeroNetwork;
	let paused = $state(false);

	function toggle() {
		paused = !paused;
		hero.setPaused(paused);
	}

	onMount(() => {
		if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) toggle();
	});
</script>

<svelte:head>
	<title>Transit Intelligence</title>
</svelte:head>

<Header />

<main>
	<section
		id="top"
		style="display:flex;flex-wrap:wrap;align-items:stretch;border-bottom:1px solid var(--ink)"
	>
		<div
			style="flex:1 1 480px;min-width:0;box-sizing:border-box;display:flex;flex-direction:column;justify-content:space-between;gap:56px;padding:clamp(40px,6vw,72px) clamp(24px,4vw,56px) clamp(32px,4vw,56px) max(clamp(20px,4vw,56px),calc((100vw - 1216px) / 2))"
		>
			<div>
				<div
					style="display:flex;gap:8px 24px;flex-wrap:wrap;font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					<span>{city.name || 'Zürich'}</span><span>Snapshot {snapshot}</span><span>
						Contract v{facts.contract_version}
					</span><span>Version 1.2.0</span>
				</div>
				<h1
					style="margin:36px 0 0;font-weight:var(--hw);font-size:clamp(40px,5.2vw,80px);line-height:1;letter-spacing:-.045em"
				>
					One timetable. A whole city, drawn as a network.
				</h1>
			</div>
			<div>
				<div style="border-top:1px solid var(--ink);padding-top:16px;max-width:460px">
					<div
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						The question
					</div>
					<p
						style="margin:10px 0 0;font-size:21px;line-height:1.35;font-weight:500;letter-spacing:-.01em"
					>
						Which version of reality should a transit system trust?
					</p>
				</div>
				<p style="margin:28px 0 0;max-width:460px;font-size:18px;line-height:1.5;color:var(--ink2)">
					Transit Intelligence models the public transport of {city.name || 'Zürich'} as a weighted network.
					Explore the timetable, find its weak points and see how one held vehicle delays others.
				</p>
				<div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:32px">
					<a
						class="btn-d"
						href="/network"
						style="display:inline-flex;align-items:center;min-height:52px;padding:0 24px;background:var(--ink);color:var(--on-ink);font-size:16px;font-weight:500"
					>
						Explore the network →
					</a>
					<a
						class="btn-l"
						href="https://github.com/Shreyas-Agarwal/transit-intelligence"
						style="display:inline-flex;align-items:center;min-height:52px;padding:0 24px;border:1px solid var(--ink);font-size:16px;font-weight:500"
					>
						Read the code ↗
					</a>
				</div>
			</div>
		</div>
		<div
			style="flex:1.25 1 520px;min-width:0;min-height:560px;position:relative;overflow:hidden;background:var(--plate);border-left:1px solid var(--ink)"
		>
			<HeroNetwork bind:this={hero} />
			<div
				style="position:absolute;left:16px;top:16px;right:16px;display:flex;gap:8px;flex-wrap:wrap;z-index:1"
			>
				<div
					style="display:flex;gap:10px;align-items:baseline;background:var(--plate);border:1px solid var(--ink);padding:8px 12px;font-size:14px"
				>
					<span
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						Mode
					</span><span style="font-weight:500">All</span>
				</div>
				<div
					style="display:flex;gap:10px;align-items:baseline;background:var(--plate);border:1px solid var(--ink);padding:8px 12px;font-size:14px"
				>
					<span
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						Band
					</span><span style="font-weight:500">AM peak</span>
				</div>
				<div
					style="display:flex;gap:10px;align-items:baseline;background:var(--plate);border:1px solid var(--ink);padding:8px 12px;font-size:14px"
				>
					<span
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						Weekday
					</span><span style="font-weight:500">Mon–Fri</span>
				</div>
			</div>
			<div
				style="position:absolute;left:16px;right:16px;bottom:16px;display:flex;gap:8px;flex-wrap:wrap;align-items:stretch;z-index:1"
			>
				<div
					style="display:flex;gap:8px 20px;flex-wrap:wrap;align-items:center;background:var(--plate);border:1px solid var(--ink);padding:10px 14px;font-size:14px;min-height:24px"
				>
					<span
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						Fig. 01 · illustrative loop
					</span>
					<span style="display:inline-flex;gap:8px;align-items:center">
						<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
							<circle
								cx="8"
								cy="8"
								r="5.5"
								fill="var(--plate)"
								stroke="var(--ink)"
								stroke-width="1.8"
							/>
						</svg>Scheduled
					</span>
					<span style="display:inline-flex;gap:8px;align-items:center">
						<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
							<circle cx="8" cy="8" r="6" fill="var(--accent)" />
						</svg>Actual
					</span>
					<span style="display:inline-flex;gap:8px;align-items:center">
						<svg width="22" height="16" viewBox="0 0 22 16" aria-hidden="true">
							<path d="M1 8H21" stroke="var(--accent)" stroke-width="2" stroke-dasharray="4 3" />
						</svg>Delay
					</span>
				</div>
				<button
					type="button"
					onclick={toggle}
					style="min-height:44px;padding:0 18px;background:var(--plate);color:var(--ink);border:1px solid var(--ink);font:500 14px 'Inter Tight',system-ui,sans-serif;cursor:pointer"
				>
					{paused ? 'Play animation' : 'Pause animation'}
				</button>
			</div>
		</div>
	</section>

	<section>
		<div
			style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box"
		>
			<div style="display:flex;flex-wrap:wrap">
				<div style="flex:1 1 260px;min-width:0;padding:36px 24px 40px 0">
					<div
						style="font-size:clamp(48px,4.6vw,68px);font-weight:300;letter-spacing:-.045em;line-height:1"
					>
						{count(facts.stations)}
					</div>
					<div style="margin-top:16px;font-size:17px;font-weight:600">Stations</div>
					<div style="margin-top:4px;font-size:15px;line-height:1.5;color:var(--ink2)">
						Stops rolled up to one node per place.
					</div>
				</div>
				<div
					style="flex:1 1 260px;min-width:0;padding:36px 24px 40px 24px;border-left:1px solid var(--hair)"
				>
					<div
						style="font-size:clamp(48px,4.6vw,68px);font-weight:300;letter-spacing:-.045em;line-height:1"
					>
						{count(facts.edges)}
					</div>
					<div style="margin-top:16px;font-size:17px;font-weight:600">Edges</div>
					<div style="margin-top:4px;font-size:15px;line-height:1.5;color:var(--ink2)">
						Station-to-station links in the weighted network.
					</div>
				</div>
				<div
					style="flex:1 1 260px;min-width:0;padding:36px 24px 40px 24px;border-left:1px solid var(--hair)"
				>
					<div
						style="font-size:clamp(48px,4.6vw,68px);font-weight:300;letter-spacing:-.045em;line-height:1"
					>
						{count(facts.weight_rows)}
					</div>
					<div style="margin-top:16px;font-size:17px;font-weight:600">Weight rows</div>
					<div style="margin-top:4px;font-size:15px;line-height:1.5;color:var(--ink2)">
						One per edge, weekday and time band.
					</div>
				</div>
				<div
					style="flex:1 1 260px;min-width:0;padding:36px 0 40px 24px;border-left:1px solid var(--hair)"
				>
					<div
						style="font-size:clamp(48px,4.6vw,68px);font-weight:300;letter-spacing:-.045em;line-height:1"
					>
						{facts.static_snapshots}
					</div>
					<div style="margin-top:16px;font-size:17px;font-weight:600">Static snapshots</div>
					<div style="margin-top:4px;font-size:15px;line-height:1.5;color:var(--ink2)">
						{formatDate(facts.first_snapshot)} to {formatDate(facts.last_snapshot)}, each kept as
						published.
					</div>
				</div>
			</div>
			<div
				style="padding:16px 0 20px;border-top:1px solid var(--hair);font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
			>
				From the export of snapshot {snapshot}
			</div>
		</div>
	</section>

	<section id="network" style="padding:0 0 clamp(64px,8vw,120px)">
		<div
			style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box"
		>
			<div
				style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:20px 0;border-top:1px solid var(--ink)"
			>
				<span
					style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					01 — Network
				</span>
				<span
					style="display:inline-flex;align-items:center;gap:8px;border:1px solid var(--ink);padding:5px 12px;font-size:13px;font-weight:500"
				>
					Live · open the map
				</span>
			</div>
			<div style="display:flex;gap:48px 80px;flex-wrap:wrap;margin-top:clamp(32px,5vw,72px)">
				<div style="flex:1 1 380px;min-width:0;max-width:560px">
					<h2
						style="margin:0;font-weight:var(--hw);font-size:clamp(36px,4.4vw,64px);line-height:1.02;letter-spacing:-.04em"
					>
						The timetable, drawn as a network.
					</h2>
					<p style="margin:28px 0 0;font-size:19px;line-height:1.55;color:var(--ink2)">
						Every stop rolls up to a station. Every pair of consecutive stations becomes an edge,
						weighted by how many trips run across it, separately for each weekday and time band.
					</p>
					<p style="margin:20px 0 0;font-size:19px;line-height:1.55;color:var(--ink2)">
						Filter by mode and weekday, and the map redraws from the exported data. No backend, no
						account.
					</p>
					<a
						class="lnk"
						href="https://github.com/Shreyas-Agarwal/transit-intelligence/blob/main/docs/architecture/adr/0015-transit-network-representation-and-silver-data-contract.md"
						style="display:inline-block;margin-top:32px;font-size:16px;font-weight:600;border-bottom:1px solid var(--ink);padding-bottom:3px"
					>
						How the network is modelled ↗
					</a>
					<a
						class="lnk"
						href="/network"
						style="display:inline-block;margin:32px 0 0 32px;font-size:16px;font-weight:600;border-bottom:1px solid var(--ink);padding-bottom:3px"
					>
						Open the map →
					</a>
				</div>
				<div style="flex:1.4 1 480px;min-width:0">
					<figure style="margin:0">
						<div
							style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3);margin-bottom:12px"
						>
							A service day in five time bands
						</div>
						<div
							style="display:flex;height:72px;border:1px solid var(--ink);font-size:13px;font-weight:500"
						>
							<div
								style="flex:6;display:flex;align-items:flex-end;padding:8px;background:var(--band);min-width:0"
							>
								Night
							</div>
							<div
								style="flex:3;display:flex;align-items:flex-end;padding:8px;background:var(--ink);color:var(--on-ink);border-left:1px solid var(--ink);min-width:0;white-space:nowrap"
							>
								AM peak
							</div>
							<div
								style="flex:7;display:flex;align-items:flex-end;padding:8px;background:var(--band2);border-left:1px solid var(--ink);min-width:0"
							>
								Midday
							</div>
							<div
								style="flex:3;display:flex;align-items:flex-end;padding:8px;background:var(--ink);color:var(--on-ink);border-left:1px solid var(--ink);min-width:0;white-space:nowrap"
							>
								PM peak
							</div>
							<div
								style="flex:5;display:flex;align-items:flex-end;padding:8px;background:var(--band);border-left:1px solid var(--ink);min-width:0"
							>
								Evening
							</div>
						</div>
						<div
							style="position:relative;height:28px;margin-top:8px;font-size:12px;color:var(--ink3)"
						>
							<span style="position:absolute;left:0">00:00</span>
							<span style="position:absolute;left:25%;transform:translateX(-50%)">06:00</span>
							<span style="position:absolute;left:37.5%;transform:translateX(-50%)">09:00</span>
							<span style="position:absolute;left:66.67%;transform:translateX(-50%)">16:00</span>
							<span style="position:absolute;left:79.17%;transform:translateX(-50%)">19:00</span>
							<span style="position:absolute;right:0">24:00</span>
						</div>
						<figcaption style="margin-top:8px;font-size:14px;line-height:1.5;color:var(--ink2)">
							<b style="font-weight:600;color:var(--ink)">Fig. 02</b>&nbsp; Bands follow the
							departure hour. Weights are averages over the feed’s validity window.
						</figcaption>
					</figure>
					<div style="margin-top:40px;border-top:1px solid var(--ink)">
						<div
							style="display:flex;gap:8px 24px;flex-wrap:wrap;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<span style="flex:0 0 120px;font-size:16px;font-weight:600">Mode</span><span
								style="flex:1 1 240px;font-size:16px;line-height:1.5;color:var(--ink2)"
							>
								Which kinds of service the edges carry.
							</span>
						</div>
						<div
							style="display:flex;gap:8px 24px;flex-wrap:wrap;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<span style="flex:0 0 120px;font-size:16px;font-weight:600">Time band</span><span
								style="flex:1 1 240px;font-size:16px;line-height:1.5;color:var(--ink2)"
							>
								Night, AM peak, midday, PM peak or evening.
							</span>
						</div>
						<div
							style="display:flex;gap:8px 24px;flex-wrap:wrap;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<span style="flex:0 0 120px;font-size:16px;font-weight:600">Weekday</span><span
								style="flex:1 1 240px;font-size:16px;line-height:1.5;color:var(--ink2)"
							>
								Monday to Sunday, one weight each.
							</span>
						</div>
					</div>
				</div>
			</div>
		</div>
	</section>

	<section id="timetable" style="padding:0 0 clamp(64px,8vw,120px)">
		<div
			style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box"
		>
			<div
				style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:20px 0;border-top:1px solid var(--ink)"
			>
				<span
					style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					02 — Timetable
				</span>
				<span
					style="display:inline-flex;align-items:center;gap:8px;border:1px solid var(--ink);padding:5px 12px;font-size:13px;font-weight:500"
				>
					Live · run or compare
				</span>
			</div>
			<div
				style="display:flex;gap:48px 80px;flex-wrap:wrap;margin-top:clamp(32px,5vw,72px);align-items:flex-start"
			>
				<div style="flex:1.4 1 480px;min-width:0">
					<figure style="margin:0">
						<div
							style="border:1px solid var(--ink);background:var(--plate);padding:20px 16px 8px 8px"
						>
							<svg
								viewBox="0 0 560 384"
								width="100%"
								style="display:block;height:auto"
								xmlns="http://www.w3.org/2000/svg"
								role="img"
								aria-label="Illustrative graphical timetable: scheduled train paths over time and distance"
							>
								<path d="M60 44H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="48"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									A
								</text><path d="M60 104H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="108"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									B
								</text><path d="M60 164H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="168"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									C
								</text><path d="M60 224H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="228"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									D
								</text><path d="M60 284H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="288"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									E
								</text><path d="M60 344H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="348"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									F
								</text><path d="M60.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="60.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:00
								</text><path d="M140.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="140.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:15
								</text><path d="M220.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="220.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:30
								</text><path d="M300.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="300.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:45
								</text><path d="M380.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="380.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:00
								</text><path d="M460.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="460.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:15
								</text><path d="M540.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="540.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:30
								</text><polyline
									points="60.0,44.0 97.3,104.0 102.7,104.0 140.0,164.0 145.3,164.0 182.7,224.0 188.0,224.0 225.3,284.0 230.7,284.0 268.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="124.0,44.0 161.3,104.0 166.7,104.0 204.0,164.0 209.3,164.0 246.7,224.0 252.0,224.0 289.3,284.0 294.7,284.0 332.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="188.0,44.0 225.3,104.0 230.7,104.0 268.0,164.0 273.3,164.0 310.7,224.0 316.0,224.0 353.3,284.0 358.7,284.0 396.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="252.0,44.0 289.3,104.0 294.7,104.0 332.0,164.0 337.3,164.0 374.7,224.0 380.0,224.0 417.3,284.0 422.7,284.0 460.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="316.0,44.0 353.3,104.0 358.7,104.0 396.0,164.0 401.3,164.0 438.7,224.0 444.0,224.0 481.3,284.0 486.7,284.0 524.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="92.0,344.0 129.3,284.0 134.7,284.0 172.0,224.0 177.3,224.0 214.7,164.0 220.0,164.0 257.3,104.0 262.7,104.0 300.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="156.0,344.0 193.3,284.0 198.7,284.0 236.0,224.0 241.3,224.0 278.7,164.0 284.0,164.0 321.3,104.0 326.7,104.0 364.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="220.0,344.0 257.3,284.0 262.7,284.0 300.0,224.0 305.3,224.0 342.7,164.0 348.0,164.0 385.3,104.0 390.7,104.0 428.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="284.0,344.0 321.3,284.0 326.7,284.0 364.0,224.0 369.3,224.0 406.7,164.0 412.0,164.0 449.3,104.0 454.7,104.0 492.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/>
							</svg>
						</div>
						<figcaption style="margin-top:12px;font-size:14px;line-height:1.5;color:var(--ink2)">
							<b style="font-weight:600;color:var(--ink)">Fig. 03</b>&nbsp; Scheduled train paths:
							time across, distance along the line down. Illustrative.
						</figcaption>
					</figure>
				</div>
				<div style="flex:1 1 380px;min-width:0;max-width:560px">
					<h2
						style="margin:0;font-weight:var(--hw);font-size:clamp(36px,4.4vw,64px);line-height:1.02;letter-spacing:-.04em"
					>
						Watch the timetable run.
					</h2>
					<p style="margin:28px 0 0;font-size:19px;line-height:1.55;color:var(--ink2)">
						Pick a date and scrub a clock. Scheduled vehicles move along the network, one service
						day at a time, trips past midnight included.
					</p>
					<p style="margin:20px 0 0;font-size:19px;line-height:1.55;color:var(--ink2)">
						Or compare two dates, and the map marks the lines that were added, removed, rerouted or
						retimed.
					</p>
					<a
						class="lnk"
						href="/network?view=run"
						style="display:inline-block;margin-top:32px;font-size:16px;font-weight:600;border-bottom:1px solid var(--ink);padding-bottom:3px"
					>
						Run the timetable →
					</a>
					<a
						class="lnk"
						href="/network?view=compare"
						style="display:inline-block;margin:32px 0 0 32px;font-size:16px;font-weight:600;border-bottom:1px solid var(--ink);padding-bottom:3px"
					>
						Compare two dates →
					</a>
				</div>
			</div>
		</div>
	</section>

	{#if weak}
		<Finding
			id="weak-points"
			label="03 — Weak points"
			heading="One closure, and stations are cut off."
			href="/analysis"
			action="analysis"
			method="How weak points are found"
			methodHref="{repo}/design/network-resilience.md"
			figures={[
				{
					value: count(weak.stations_cut),
					text: `of ${count(weak.stations)} stations are single points of failure: close one and others lose their connection to the rest.`
				}
			]}
			note="Weekdays, all day, counting walks up to {weak.walk_m} m. The {count(
				weak.stations
			)} stations are the largest connected part of the {count(facts.stations)}."
		>
			<p>
				Close a station or a link and see who is cut off, and what the closure does to other
				journeys.
			</p>
		</Finding>
	{/if}

	{#if holds && facts.delay_date}
		<Finding
			id="delays"
			label="04 — Delays"
			heading="Hold one vehicle. Watch who waits."
			href="/delays"
			action="simulation"
			method="How delays spread"
			methodHref="{repo}/design/delay-cascade.md"
			figures={holds.reaching_nobody.map((hold) => ({
				value: `${Math.round(hold.share * 100)}%`,
				text: `of ${hold.minutes}-minute holds make no other trip late.`
			}))}
			note="Simulated on the timetable of {formatDate(
				facts.delay_date
			)}, holds starting in the hour from {holdHour}. Compare places and times with it; do not predict minutes."
		>
			<p>
				Hold a tram or bus at any stop and the simulation follows which other trips it makes late,
				and for how long.
			</p>
		</Finding>
	{/if}

	<section id="next" style="background:var(--band);padding:0 0 clamp(64px,8vw,120px)">
		<div
			style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box"
		>
			<div
				style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:20px 0;border-top:1px solid var(--ink)"
			>
				<span
					style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					05 — Next
				</span>
				<span
					style="display:inline-flex;align-items:center;gap:8px;border:1px solid var(--ink);background:var(--plate);padding:5px 12px;font-size:13px;font-weight:500"
				>
					<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
						<circle cx="6" cy="6" r="5" fill="var(--accent)" />
					</svg>Not built yet
				</span>
			</div>
			<div
				style="display:flex;gap:48px 80px;flex-wrap:wrap;margin-top:clamp(32px,5vw,72px);align-items:flex-start"
			>
				<div style="flex:1 1 380px;min-width:0;max-width:560px">
					<h2
						style="margin:0;font-weight:var(--hw);font-size:clamp(44px,6vw,92px);line-height:.98;letter-spacing:-.045em"
					>
						Scheduled against actual.
					</h2>
					<p style="margin:28px 0 0;font-size:19px;line-height:1.55;color:var(--ink2)">
						Everything above comes from the timetable. Next, live trip updates will be joined onto
						the network by the GTFS ids, untouched, with a measured match rate. Wherever a vehicle
						and its timetable disagree, the map will show it.
					</p>
					<div style="margin-top:36px;border-top:1px solid var(--ink)">
						<div
							style="display:flex;gap:16px;align-items:flex-start;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<svg
								width="22"
								height="22"
								viewBox="0 0 22 22"
								aria-hidden="true"
								style="flex:none;margin-top:1px"
							>
								<circle
									cx="11"
									cy="11"
									r="7"
									fill="var(--plate)"
									stroke="var(--ink)"
									stroke-width="2"
								/>
							</svg>
							<div>
								<div style="font-size:17px;font-weight:600">Scheduled</div>
								<div style="margin-top:2px;font-size:15px;line-height:1.5;color:var(--ink2)">
									Where the timetable says the vehicle should be.
								</div>
							</div>
						</div>
						<div
							style="display:flex;gap:16px;align-items:flex-start;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<svg
								width="22"
								height="22"
								viewBox="0 0 22 22"
								aria-hidden="true"
								style="flex:none;margin-top:1px"
							>
								<circle cx="11" cy="11" r="8" fill="var(--accent)" />
							</svg>
							<div>
								<div style="font-size:17px;font-weight:600">Actual</div>
								<div style="margin-top:2px;font-size:15px;line-height:1.5;color:var(--ink2)">
									Where live updates say it is.
								</div>
							</div>
						</div>
						<div
							style="display:flex;gap:16px;align-items:flex-start;padding:16px 0;border-bottom:1px solid var(--hair)"
						>
							<svg
								width="22"
								height="22"
								viewBox="0 0 22 22"
								aria-hidden="true"
								style="flex:none;margin-top:1px"
							>
								<path
									d="M1 11H21"
									stroke="var(--accent)"
									stroke-width="2.4"
									stroke-dasharray="4 3"
								/>
							</svg>
							<div>
								<div style="font-size:17px;font-weight:600">Delay</div>
								<div style="margin-top:2px;font-size:15px;line-height:1.5;color:var(--ink2)">
									The gap between the two. The only place colour appears.
								</div>
							</div>
						</div>
					</div>
				</div>
				<div style="flex:1.4 1 480px;min-width:0">
					<figure style="margin:0">
						<div
							style="border:1px solid var(--ink);background:var(--plate);padding:20px 16px 8px 8px"
						>
							<svg
								viewBox="0 0 560 384"
								width="100%"
								style="display:block;height:auto"
								xmlns="http://www.w3.org/2000/svg"
								role="img"
								aria-label="Illustrative graphical timetable: scheduled paths in grey, actual paths in ink when on time and in the accent colour when late"
							>
								<path d="M60 44H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="48"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									A
								</text><path d="M60 104H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="108"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									B
								</text><path d="M60 164H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="168"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									C
								</text><path d="M60 224H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="228"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									D
								</text><path d="M60 284H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="288"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									E
								</text><path d="M60 344H540" stroke="var(--hair)" stroke-width="1" /><text
									x="44"
									y="348"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="end"
									font-family="Inter Tight, sans-serif"
								>
									F
								</text><path d="M60.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="60.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:00
								</text><path d="M140.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="140.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:15
								</text><path d="M220.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="220.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:30
								</text><path d="M300.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="300.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									07:45
								</text><path d="M380.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="380.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:00
								</text><path d="M460.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="460.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:15
								</text><path d="M540.0 34V354" stroke="var(--grat)" stroke-width="1" /><text
									x="540.0"
									y="370"
									font-size="11"
									fill="var(--ink3)"
									text-anchor="middle"
									font-family="Inter Tight, sans-serif"
								>
									08:30
								</text><polyline
									points="60.0,44.0 97.3,104.0 102.7,104.0 140.0,164.0 145.3,164.0 182.7,224.0 188.0,224.0 225.3,284.0 230.7,284.0 268.0,344.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="124.0,44.0 161.3,104.0 166.7,104.0 204.0,164.0 209.3,164.0 246.7,224.0 252.0,224.0 289.3,284.0 294.7,284.0 332.0,344.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="188.0,44.0 225.3,104.0 230.7,104.0 268.0,164.0 273.3,164.0 310.7,224.0 316.0,224.0 353.3,284.0 358.7,284.0 396.0,344.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="252.0,44.0 289.3,104.0 294.7,104.0 332.0,164.0 337.3,164.0 374.7,224.0 380.0,224.0 417.3,284.0 422.7,284.0 460.0,344.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="316.0,44.0 353.3,104.0 358.7,104.0 396.0,164.0 401.3,164.0 438.7,224.0 444.0,224.0 481.3,284.0 486.7,284.0 524.0,344.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="92.0,344.0 129.3,284.0 134.7,284.0 172.0,224.0 177.3,224.0 214.7,164.0 220.0,164.0 257.3,104.0 262.7,104.0 300.0,44.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="156.0,344.0 193.3,284.0 198.7,284.0 236.0,224.0 241.3,224.0 278.7,164.0 284.0,164.0 321.3,104.0 326.7,104.0 364.0,44.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="220.0,344.0 257.3,284.0 262.7,284.0 300.0,224.0 305.3,224.0 342.7,164.0 348.0,164.0 385.3,104.0 390.7,104.0 428.0,44.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="284.0,344.0 321.3,284.0 326.7,284.0 364.0,224.0 369.3,224.0 406.7,164.0 412.0,164.0 449.3,104.0 454.7,104.0 492.0,44.0"
									fill="none"
									stroke="var(--mid)"
									stroke-width="1"
									stroke-linejoin="round"
								/><polyline
									points="60.0,44.0 97.3,104.0 102.7,104.0 140.0,164.0 145.3,164.0 182.7,224.0 188.0,224.0 225.3,284.0 230.7,284.0 268.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="124.0,44.0 161.3,104.0 166.7,104.0 204.0,164.0 209.3,164.0 246.7,224.0 252.0,224.0 289.3,284.0 294.7,284.0 332.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="188.0,44.0 231.7,104.0 237.1,104.0 280.8,164.0 286.1,164.0 329.9,224.0 335.2,224.0 378.9,284.0 384.3,284.0 428.0,344.0"
									fill="none"
									stroke="var(--accent)"
									stroke-width="2.6"
									stroke-linejoin="round"
								/><polyline
									points="252.0,44.0 292.5,104.0 297.9,104.0 338.4,164.0 343.7,164.0 384.3,224.0 389.6,224.0 430.1,284.0 435.5,284.0 476.0,344.0"
									fill="none"
									stroke="var(--accent)"
									stroke-width="2.6"
									stroke-linejoin="round"
								/><polyline
									points="316.0,44.0 353.3,104.0 358.7,104.0 396.0,164.0 401.3,164.0 438.7,224.0 444.0,224.0 481.3,284.0 486.7,284.0 524.0,344.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="92.0,344.0 129.3,284.0 134.7,284.0 172.0,224.0 177.3,224.0 214.7,164.0 220.0,164.0 257.3,104.0 262.7,104.0 300.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="156.0,344.0 198.7,284.0 204.0,284.0 246.7,224.0 252.0,224.0 294.7,164.0 300.0,164.0 342.7,104.0 348.0,104.0 390.7,44.0"
									fill="none"
									stroke="var(--accent)"
									stroke-width="2.6"
									stroke-linejoin="round"
								/><polyline
									points="220.0,344.0 257.3,284.0 262.7,284.0 300.0,224.0 305.3,224.0 342.7,164.0 348.0,164.0 385.3,104.0 390.7,104.0 428.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><polyline
									points="284.0,344.0 321.3,284.0 326.7,284.0 364.0,224.0 369.3,224.0 406.7,164.0 412.0,164.0 449.3,104.0 454.7,104.0 492.0,44.0"
									fill="none"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-linejoin="round"
								/><path
									d="M353.3 284H378.9"
									stroke="var(--ink)"
									stroke-width="1.6"
									stroke-dasharray="4 3"
								/><circle
									cx="353.3"
									cy="284"
									r="5"
									fill="var(--plate)"
									stroke="var(--ink)"
									stroke-width="1.8"
								/><circle cx="378.9" cy="284" r="5.5" fill="var(--accent)" /><text
									x="390.9"
									y="276"
									font-size="12"
									font-weight="600"
									fill="var(--ink)"
									font-family="Inter Tight, sans-serif"
								>
									+5 min
								</text>
							</svg>
						</div>
						<figcaption style="margin-top:12px;font-size:14px;line-height:1.5;color:var(--ink2)">
							<b style="font-weight:600;color:var(--ink)">Fig. 04</b>&nbsp; Scheduled paths in grey,
							actual paths in ink when on time and in colour when late. Illustrative.
						</figcaption>
					</figure>
				</div>
			</div>
		</div>
	</section>

	<section id="method" style="padding:0 0 clamp(64px,8vw,120px)">
		<div
			style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box"
		>
			<div
				style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:20px 0;border-top:1px solid var(--ink)"
			>
				<span
					style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					06 — Method
				</span>
				<span
					style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
				>
					Silver data contract, version {facts.contract_version}
				</span>
			</div>
			<h2
				style="margin:clamp(32px,5vw,72px) 0 0;max-width:900px;font-weight:var(--hw);font-size:clamp(36px,4.4vw,64px);line-height:1.02;letter-spacing:-.04em"
			>
				Built to be checked.
			</h2>
			<div style="display:flex;gap:40px;flex-wrap:wrap;margin-top:56px">
				<div style="flex:1 1 280px;min-width:0;border-top:1px solid var(--ink);padding-top:20px">
					<div
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						i
					</div>
					<h3
						style="margin:16px 0 0;font-size:22px;font-weight:600;letter-spacing:-.02em;line-height:1.2"
					>
						Ids are never rewritten
					</h3>
					<p style="margin:12px 0 0;font-size:17px;line-height:1.55;color:var(--ink2)">
						Live feeds refer to trip, stop and route ids. They pass through the data layer verbatim,
						so a live update can always find its place on the network.
					</p>
				</div>
				<div style="flex:1 1 280px;min-width:0;border-top:1px solid var(--ink);padding-top:20px">
					<div
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						ii
					</div>
					<h3
						style="margin:16px 0 0;font-size:22px;font-weight:600;letter-spacing:-.02em;line-height:1.2"
					>
						Defects are counted, not dropped
					</h3>
					<p style="margin:12px 0 0;font-size:17px;line-height:1.55;color:var(--ink2)">
						Malformed rows go to quarantine with a tally. Nothing disappears silently, and the
						numbers on this page can be traced back.
					</p>
				</div>
				<div style="flex:1 1 280px;min-width:0;border-top:1px solid var(--ink);padding-top:20px">
					<div
						style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:500;color:var(--ink3)"
					>
						iii
					</div>
					<h3
						style="margin:16px 0 0;font-size:22px;font-weight:600;letter-spacing:-.02em;line-height:1.2"
					>
						Every output carries its contract
					</h3>
					<p style="margin:12px 0 0;font-size:17px;line-height:1.55;color:var(--ink2)">
						Each dataset ships with its version, boundary, row counts, diagnostics and warnings, so
						a consumer can check what it is reading.
					</p>
				</div>
			</div>
		</div>
	</section>
</main>

<Footer />
