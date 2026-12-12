<script lang="ts">
	import { onMount } from 'svelte';

	import { followSystemTheme } from '#lib/theme.ts';
	import '../app.css';

	let { children } = $props();

	onMount(followSystemTheme);
</script>

{@render children()}
