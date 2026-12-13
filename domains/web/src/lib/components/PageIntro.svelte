<script lang="ts">
	import { PAGES } from '#lib/pages.ts';

	// A map page's heading and summary. The panels say the same things visually, so these
	// are for screen readers and search engines, and shown in full without JavaScript.
	let { path }: { path: string } = $props();

	const page = $derived(PAGES.find((p) => p.path === path));
	const heading = $derived(page?.title.split(' — ')[0]);
</script>

<h1 class="hidden">{heading}</h1>
<p class="hidden">{page?.description}</p>
<noscript>
	<div class="plain">
		<strong>{heading}</strong>
		<p>{page?.description}</p>
		<p>The map and the figures need JavaScript.</p>
	</div>
</noscript>

<style>
	.hidden {
		position: absolute;
		width: 1px;
		height: 1px;
		margin: -1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
	.plain {
		padding: 16px 20px;
		border-bottom: 1px solid var(--ink);
		line-height: 1.5;
	}
	.plain p {
		margin: 8px 0 0;
	}
</style>
