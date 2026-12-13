<script lang="ts">
	import type { Snippet } from 'svelte';

	// A landing page section for one result: what it says, the numbers, where to check it.
	let {
		id,
		label,
		heading,
		href,
		action,
		method,
		methodHref,
		figures,
		note,
		children
	}: {
		id: string;
		label: string;
		heading: string;
		href: string;
		action: string;
		method: string;
		methodHref: string;
		figures: { value: string; text: string }[];
		note: string;
		children: Snippet;
	} = $props();
</script>

<section {id}>
	<div class="wrap">
		<div class="rule">
			<span class="label">{label}</span>
			<span class="chip">Live · open the {action}</span>
		</div>
		<div class="columns">
			<div class="words">
				<h2>{heading}</h2>
				{@render children()}
				<div class="links">
					<a class="lnk" href={methodHref}>{method} ↗</a>
					<a class="lnk" {href}>Open the {action} →</a>
				</div>
			</div>
			<div class="numbers">
				{#each figures as figure (figure.text)}
					<div class="figure">
						<strong>{figure.value}</strong>
						<span>{figure.text}</span>
					</div>
				{/each}
				<p>{note}</p>
			</div>
		</div>
	</div>
</section>

<style>
	section {
		padding: 0 0 clamp(64px, 8vw, 120px);
	}
	.wrap {
		max-width: 1328px;
		margin: 0 auto;
		padding: 0 clamp(20px, 4vw, 56px);
		box-sizing: border-box;
	}
	.rule {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		flex-wrap: wrap;
		padding: 20px 0;
		border-top: 1px solid var(--ink);
	}
	.label {
		font-size: 12px;
		letter-spacing: 0.12em;
		text-transform: uppercase;
		font-weight: 500;
		color: var(--ink3);
	}
	.chip {
		border: 1px solid var(--ink);
		padding: 5px 12px;
		font-size: 13px;
		font-weight: 500;
	}
	.columns {
		display: flex;
		flex-wrap: wrap;
		gap: 48px 80px;
		margin-top: clamp(32px, 5vw, 72px);
	}
	.words {
		flex: 1 1 380px;
		min-width: 0;
		max-width: 560px;
	}
	h2 {
		margin: 0;
		font-weight: var(--hw);
		font-size: clamp(36px, 4.4vw, 64px);
		line-height: 1.02;
		letter-spacing: -0.04em;
	}
	.words :global(p) {
		margin: 20px 0 0;
		font-size: 19px;
		line-height: 1.55;
		color: var(--ink2);
	}
	.links {
		display: flex;
		flex-wrap: wrap;
		gap: 16px 32px;
		margin-top: 32px;
	}
	.links a {
		font-size: 16px;
		font-weight: 600;
		border-bottom: 1px solid var(--ink);
		padding-bottom: 3px;
	}
	.numbers {
		flex: 1.4 1 480px;
		min-width: 0;
	}
	.figure {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 8px 32px;
		padding: 24px 0;
		border-top: 1px solid var(--ink);
	}
	.figure strong {
		flex: 0 0 auto;
		min-width: 3.2em;
		font-size: clamp(56px, 6vw, 92px);
		font-weight: 300;
		letter-spacing: -0.045em;
		line-height: 1;
	}
	.figure span {
		flex: 1 1 240px;
		font-size: 17px;
		line-height: 1.5;
	}
	.numbers p {
		margin: 0;
		padding-top: 12px;
		border-top: 1px solid var(--hair);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink2);
	}
</style>
