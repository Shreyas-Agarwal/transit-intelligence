# web

The site: a home page, the network map, the network analysis and the delay cascade, built as static
files with SvelteKit
([ADR 0013](../../docs/architecture/adr/0013-adopt-polyglot-domain-driven-monorepo-architecture.md#amendments)).
The map has no basemap, and nothing is loaded from another server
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
uv run python -m ingestion.transform.export_web zurich basel bern lausanne geneve interlaken switzerland \
  --map-only switzerland \
  --out ../../web/static/data --facts ../../web/src/lib/facts.json
```

Each city gets a folder, and `cities.json` lists them in the order given, the first being the
site's default. The site reads them through the API (`/api/cities/<city>/files/<name>`), so the
API must be running, and a city chosen in the header opens every page on that city. `--map-only` exports a city's map alone, with no analysis or delay pages: the whole country has too
many stations for the single-point-of-failure search. A static build reads the folders directly.

`src/lib/facts.json` is committed, by city: the home page is built from it.

The Access page reads `static/data/access/`, which `export_access` writes (see
[the transform's README](../ingestion/transform/README.md#reachability-dataset-access_dataset-and-its-export)),
through `/api/access`; picking a station asks the API's routing engine. The published site does not
carry it yet: its link is hidden there, and it is not in the sitemap.
Its mode selector reads `modes.json`, `modes_stations.json` and `cells_r<N>_no_<mode>.json`, and is hidden without them.
Its closures read `closures.json`, `closures_stations.json` and `cells_r<N>_closed_<name>.json` in the same way.
`/access/municipalities` shows the municipality layer (`municipalities.json`, `frequency.json`) the same way.

The Delays page also needs the delay experiments of the same snapshot to have been run before the
export (see [the transform's README](../ingestion/transform/README.md#delay-cascades)). It simulates
in a web worker, with `src/lib/delays/cascade.ts`, a port of the Python rules that both are tested
against. The port also records which vehicle caused each wait, from which the page tells secondary
delays (held up by the held trip) from tertiary ones and those further on.

The analysis page reads the same export; see [network resilience](../../docs/design/network-resilience.md)
and [delay cascades](../../docs/design/delay-cascade.md).

## Compare and Run without the API (the published site)

The public site has no server ([ADR 0020](../../docs/architecture/adr/0020-static-published-dataset.md)).
Built with `PUBLIC_DATA_MODE=static`, Compare and Run read the files in `static/data/published/`
and offer only the dates and pairs there. To try it, from the repository root:

```bash
mise run publish:data
cd domains/web
PUBLIC_DATA_MODE=static npm run build
npm run preview
```

## Deploy

The public site is at `transit.agarwal.systems`, on Vercel. Vercel cannot build it, because the
data is on this machine, so it is built here and uploaded prebuilt ([vercel.json](vercel.json)).

Once: install the CLI (`npm i -g vercel`), then in this folder `vercel login` and `vercel link`,
and add the domain to the project in Vercel. Leave the project unconnected from Git.

Each time, with the map data exported (see [Data](#data)):

```bash
git tag -a site-YYYY-MM-DD -m "Public site"   # deploy a tagged commit, not a moving branch
make publish                                  # or `mise run publish` from the root
```

The export rewrites `src/lib/facts.json`: commit that before tagging. `make publish` exports
Compare and Run, builds, checks that the build is complete and within 100 MB, and deploys.

The timetable data is from [opentransportdata.swiss](https://opentransportdata.swiss), whose
[terms of use](https://opentransportdata.swiss/en/terms-of-use/) require it to be named as the
source. Water and borders are from OpenStreetMap, under the ODbL. Both are credited on the site.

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
| `src/lib/analysis`   | The closure simulation and its queries             |
| `src/lib/delays`     | The delay simulation and its summaries             |
| `src/routes`         | The pages                                          |
| `scripts`            | Builds the context layer                           |
