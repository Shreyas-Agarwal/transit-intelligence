<script lang="ts">
	import { toggleTheme } from '#lib/theme.ts';
</script>

<header style="border-bottom:1px solid var(--ink)">
	<div
		style="max-width:1328px;margin:0 auto;padding:0 clamp(20px,4vw,56px);box-sizing:border-box;display:flex;align-items:center;justify-content:space-between;gap:16px 32px;flex-wrap:wrap;padding-top:14px;padding-bottom:14px;min-height:72px"
	>
		<a href="/" style="display:flex;align-items:center;gap:14px">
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
			<span style="font-size:18px;font-weight:600;letter-spacing:-.02em">Transit Intelligence</span>
		</a>
		<nav style="display:flex;gap:12px 32px;flex-wrap:wrap;font-size:15px;font-weight:500">
			<a class="lnk" href="/network">Network</a>
			<a class="lnk" href="/#timetable">Timetable</a>
			<a class="lnk" href="/#reality">Reality</a>
			<a class="lnk" href="/#method">Method</a>
		</nav>
		<div style="display:flex;align-items:center;gap:20px">
			<a class="lnk" href="https://agarwal.systems" style="font-size:15px;font-weight:500">
				agarwal.systems ↗
			</a>
			<button type="button" class="theme btn-l" onclick={toggleTheme}>
				<span class="when-light">Dark mode</span>
				<span class="when-dark">Light mode</span>
			</button>
		</div>
	</div>
</header>

<style>
	.theme {
		min-height: 36px;
		padding: 0 12px;
		border: 1px solid var(--ink);
		background: transparent;
		color: var(--ink);
		font:
			500 14px 'Inter Tight',
			system-ui,
			sans-serif;
		cursor: pointer;
	}
</style>
