# ADR 0018: Web Application and Map Context Data

## Status

Accepted

## Date

2026-12-13

## Related

* [ADR 0012](0012-browser-local-self-service-analytics-studio.md): static analytics in the browser.
* [ADR 0013](0013-adopt-polyglot-domain-driven-monorepo-architecture.md#amendments): SvelteKit for the frontend.
* [ADR 0017](0017-edge-geometry.md): the lines the map draws.

## Context

Stage 5 adds the site: a home page and a map of the network. It needs a place in the repository, a
fixed dependency list and a way to get Silver data into the browser. The map has no tile basemap, so
without water and borders a reader cannot tell where the lines run, above all for trains that leave
Switzerland.

## Decision

### 1. A `web` domain

`domains/web` is a static SvelteKit site with its own `make ci`. It has no server code.

### 2. Dependencies

Runtime: `@duckdb/duckdb-wasm`, `maplibre-gl`.

Build and test: `svelte`, `@sveltejs/kit`, `@sveltejs/adapter-static`,
`@sveltejs/vite-plugin-svelte`, `vite`, `typescript`, `svelte-check`, `vitest`, `eslint`,
`@eslint/js`, `eslint-plugin-svelte`, `typescript-eslint`, `globals`, `prettier`,
`prettier-plugin-svelte`.

Versions are pinned in `package.json`. The Inter Tight font files are vendored under the SIL Open
Font License. Adding to this list needs the operator's consent.

### 3. Data reaches the browser as a snapshot export

`ingestion.transform.export_web` writes three small Parquet files and `meta.json` from the latest
graph snapshot. The site reads them with DuckDB WASM and refuses another contract version. The
export is not committed.

### 4. Water and borders come from OpenStreetMap, once

`scripts/fetch-context.mjs` asks the public Overpass service for lakes, the main rivers, the Zurich
city boundary and country borders, simplifies them and writes `static/context/context.geojson`.
That file is committed, so neither the site nor CI calls OpenStreetMap.

The file is under the ODbL 1.0, like its source, and the map credits OpenStreetMap contributors.

The layer is only drawn. The city boundary does not decide which stops count as Zurich; that would
change the Silver subset and needs its own decision.

## Consequences

* A newer map means running the script again and committing the result.
* The repository holds a data file under a licence other than the code's.
* Lines between stations are still straight (ADR 0017), so some cross a lake they really go round.

## Alternatives considered

* **swisstopo.** Attribution only, but it needs format and coordinate conversion, and country
  borders beyond Switzerland's neighbours would need a second source.
* **A tile basemap.** An outside provider and request on every visit, and it competes with the network.
* **Natural Earth.** Public domain and small, but too coarse for the shore of Lake Zurich.
