# web

The site: a home page and the network map, built as static files with SvelteKit
([ADR 0013](../../docs/architecture/adr/0013-adopt-polyglot-domain-driven-monorepo-architecture.md#amendments)).
There is no basemap, and nothing is loaded from another server
([ADR 0018](../../docs/architecture/adr/0018-web-application-and-map-context.md)). The network view
needs no backend; the Compare and Run views call [the API](../api/README.md) under `/api`.

## Run it

Needs the toolchain from `mise.toml` on your `PATH`.

```bash
make dev   # http://localhost:5173, the map at /network; `mise dev` also starts the API
make ci    # what CI runs: install, lint, typecheck, test, build
```

## Data

The map reads `static/data/`, which is not committed. From `domains/ingestion/transform`, after a
transform run:

```bash
uv run python -m ingestion.transform.export_web \
  --out ../../web/static/data --facts ../../web/src/lib/facts.json
```

`src/lib/facts.json` is committed: the home page is built from it.

## Compare and Run without the API

The public site has no server ([ADR 0020](../../docs/architecture/adr/0020-static-published-dataset.md)).
Built with `PUBLIC_DATA_MODE=static`, Compare and Run read the files in `static/data/published/`
and offer only the dates and pairs there. To try it, from the repository root:

```bash
mise run publish:data
cd domains/web
PUBLIC_DATA_MODE=static npm run build
npm run preview
```

## Water and borders

`static/context/context.geojson` is committed and derived from OpenStreetMap (ODbL, see
[its README](static/context/README.md)). Rebuild it only when the map needs newer shapes:

```bash
node scripts/fetch-context.mjs
```

## Layout

| Path                 | Contents                                           |
| -------------------- | -------------------------------------------------- |
| `src/lib/data`       | All data loading (DuckDB WASM and the API)         |
| `src/lib/map`        | The map, in plain TypeScript                       |
| `src/lib/components` | Header, footer and the illustrative hero animation |
| `src/routes`         | The two pages                                      |
| `scripts`            | Builds the context layer                           |
