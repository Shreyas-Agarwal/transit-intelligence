# Transit Intelligence

**How well does a public transport network actually connect the places it serves, at every hour, and where does it break?**

Transit Intelligence models the whole Swiss public transport network, all 34,735 stations and every scheduled trip, as a time-dependent graph. It computes how many places each station reaches in 30, 60 and 90 minutes, at 18 times of day and week, and maps the result onto H3 hexagons across the country. On top of that it finds single points of failure and simulates how one delayed tram spreads lateness through a city.

[**Live site**](https://transit.agarwal.systems) · [Architecture](docs/ARCHITECTURE.md) · [Research notes](docs/research/) · [Decision records](docs/architecture/adr/README.md) · [Roadmap](docs/roadmap/!readme.md)

<p align="center">
  <img src="docs/assets/access-national.png" alt="The Access page: Switzerland on H3 hexagons, coloured by the places reachable within 60 minutes from a station, weekday 12:00" />
</p>

---

## What it shows

### Reachability across the country (Access)

Every station is an origin and every one of the 23,490 places in Switzerland is a destination. For each station the engine runs six departures five minutes apart and takes the median.

- **The map.** H3 hexagons at resolution 6 (36 km²) or 7 (5 km²), coloured by places reachable within 30, 60 or 90 minutes, from a station or towards it.
- **Time.** Weekday, Saturday and Sunday, first departures from 06:00 to 23:00. Any cell can be compared with any other ("change from"), so the evening collapse of rural service becomes a map, not a statistic.
- **One station.** Pick a station and the places it reaches are drawn on top, with its profile through the day.
- **Without a mode.** Take out buses, trains, trams, ferries or cable cars and see what reach is left, or what is lost. It is a thought experiment: nothing replaces the missing mode.
- **Inequality.** A land-weighted Gini and Lorenz curve at resolutions 6, 7 and 8, shown side by side because the coefficient depends on the cell size.

<table>
  <tr>
    <td width="50%"><img src="docs/assets/access-change.png" alt="Change in places reached within 60 minutes between weekday 06:00 and 23:00, on hexagons, in orange" /><br><sub>Weekday 23:00 against 06:00: the rural network is gone by night (orange is a loss).</sub></td>
    <td width="50%"><img src="docs/assets/access-night.png" alt="Places reached within 60 minutes on a Sunday at 23:00" /><br><sub>Sunday 23:00: only the main lines still reach anywhere.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/access-station.png" alt="The places reachable within 90 minutes from one station in Chur, drawn over the hexagons" /><br><sub>One station (Chur) and the places it reaches.</sub></td>
    <td width="50%"><img src="docs/assets/municipalities.png" alt="Swiss municipalities coloured by places reached in 60 minutes, the lowest tenth outlined" /><br><sub>Municipalities, with the lowest tenth of reach outlined.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/access-no-rail.png" alt="Places lost within 60 minutes when every train is taken out, weekday 12:00, darkest around Zürich and Bern and along the main lines" /><br><sub>What is lost without trains: half of all connections within an hour.</sub></td>
    <td width="50%"><img src="docs/assets/access-no-bus.png" alt="Places still reached within 60 minutes when every bus is taken out, weekday 12:00: scattered hexagons along railway lines" /><br><sub>What is left without buses: scattered cells, mostly along the railways.</sub></td>
  </tr>
</table>

### Weak points (Analysis)

Close a station or a link and see which stations are cut off and how many daily trips sit behind it. The count of single points of failure depends heavily on how far people may walk between stops, so the page states the walking limit with every number.

### Delay cascades (Delays)

Hold a tram or bus at a stop for 3 to 30 minutes and watch which trips become late, and by how much, through missed connections and held departures. 860,223 holds were simulated on one Zürich weekday; the browser reruns any of them in a web worker.

### Network and timetable (Network)

The timetable as a map, filtered by mode, weekday and time band; scheduled vehicles running along it; and a comparer for what changed between two timetable dates.

---

## Findings so far

From the [research notes](docs/research/). Timetable year 2027 unless stated.

| Question | Finding |
| --- | --- |
| How unequal is reach? | Median R(60) of a station is 678 places in canton Zürich and 17 in Obwalden. 7.5% of Swiss stations reach no place within an hour. |
| What happens at night? | At 23:00 on a weekday, 40% of stations that have service at noon reach fewer than 10 places within an hour. The median station reaches 14. |
| Where does the evening hit hardest? | The median station in Appenzell Innerrhoden keeps none of its noon reach at 21:00; Jura keeps 7%. Basel-Stadt and Geneva keep 81%. |
| What does reach rest on? | On a weekday at noon, 68% of journeys within an hour ride more than one mode, and 65% of those with a train start on a bus. Without trains, 52% of connections within an hour are lost. |
| Do delays grow linearly? | No. In Zürich, holding a tram ten times longer (3 to 30 minutes) passes on more than 300 times the lateness. |
| Does the walking limit matter? | Allowing walks up to 250 m instead of listed transfers only cuts Zürich's single points of failure from 58 to 43; up to 400 m, to 20. |

These come from the scheduled timetable. They describe what the network offers, not what ran on the day.

---

## How it is built

```text
opentransportdata.swiss (static GTFS)
        │
        ▼
 Rust downloader ─► Bronze: raw feeds, versioned, crash-safe
        │
        ▼
 Python + Polars ─► Silver: typed stations, edges, trips, journey patterns (Parquet, data contract v4)
        │
        ├──► Rust routing engine ─► reachability for every origin, day and time
        │            │
        │            └─► H3 cells (h3o), land share, canton ─► Access dataset
        │
        ├──► Closure and cascade simulations (Python, ported to TypeScript and tested against each other)
        │
        ▼
 FastAPI (read-only) ◄── SvelteKit + MapLibre GL + DuckDB WASM
        │
        ▼
 Static build ─► Vercel (transit.agarwal.systems)
```

**The routing engine** is a round-based earliest-arrival search in Rust with no new dependencies. Against a spec that feared core-days of compute:

| | |
| --- | --- |
| One query | 0.4 ms mean, 2.5 ms worst |
| Every station, six departures (208,410 queries) | 28 s on 16 threads, 290 MB peak |
| All 18 day and time cells | about 11 minutes end to end |
| Correctness | Every earliest arrival matches an independent label-setting search on 400 random timetables, and every journey is rebuilt and checked leg by leg |

**The national network** has 35,699 stations, 90,915 edges and 2.2 million time-banded edge weights, built in 3.5 minutes under a 3 GB memory cap. Every build checks its own invariants and refuses to publish on failure.

**The site** has no server and no basemap. Water and borders are drawn from a committed OpenStreetMap extract; queries run in the browser with DuckDB WASM; heavy simulations run in web workers.

| Layer | Technology |
| --- | --- |
| Acquisition and routing | Rust (`h3o`, `arrow`, `parquet`) |
| Transform and network model | Python, Polars, Parquet |
| API | FastAPI, Polars |
| Frontend | SvelteKit, TypeScript, MapLibre GL, DuckDB WASM |
| Real-time ledger | Redpanda; poller written, deferred |

---

## Engineering practice

- **24 architecture decision records**, including retired ones. Each decision is written when it is implemented, not before.
- **Sprint specs, retrospectives and closure reports** for every sprint since the start ([roadmap](docs/roadmap/!readme.md)).
- **One `make ci` per domain:** `cargo fmt`, `clippy`, `cargo test`, `ruff`, `pyright` (blocking), `pytest`, ESLint, `svelte-check`, Vitest.
- **Repository governance:** commit conventions, markdownlint, Vale prose linting, gitleaks, Renovate.
- **Human-led, AI-assisted.** The rules agents work under are in [AGENTS.md](AGENTS.md) and [ADR 0005](docs/architecture/adr/0005-ai-assisted-development-governance.md).

---

## Status

| Component | State |
| --- | --- |
| National static network, all of Switzerland | Working |
| City views: Zürich, Basel, Bern, Lausanne, Geneva, Interlaken | Working |
| Network map, timetable comparer, vehicle animation | Live |
| Weak points and closures | Live |
| Delay cascade simulation | Live |
| Access: national reachability on H3 hexagons, by day and time | Working locally; not yet on the public site |
| Real-time ingestion (GTFS-RT) | Poller written, deferred |

**Now (Phase 2, Sprint 09, draft):** add the resident population per hexagon, so the map says how many *people* live where reach is low, not how much land; then model expected accessibility from terrain and settlement and map where the network does better or worse than that.

**Why static before real time:** a model proven on a whole country's feeds is a better foundation for live data than one shaped around a single city. The reasoning is in the [December 2026 rebaseline](docs/roadmap/rebaseline-2026-12.md).

---

## Running locally

Install the toolchain in `mise.toml` (`mise install`), then from the repository root:

```bash
mise run ingestion:gtfs-static    # download the latest Swiss static feed into data/bronze
mise run ingestion:transform      # build Silver and the network; peaks at about 3 GB of memory
cd domains/ingestion/transform && uv run python -m ingestion.transform.export_web zurich \
  --out ../../web/static/data --facts ../../web/src/lib/facts.json && cd -
mise dev                          # site and API together: http://localhost:5173
```

The Access and Delays pages need their datasets built first; see the [transform README](domains/ingestion/transform/README.md). Each domain has its own README: [transform](domains/ingestion/transform/README.md), [API](domains/api/README.md), [web](domains/web/README.md). Publishing the static site is described in [ADR 0020](docs/architecture/adr/0020-static-published-dataset.md).

---

## Repository layout

Organised by domain, not by language ([ADR 0013](docs/architecture/adr/0013-adopt-polyglot-domain-driven-monorepo-architecture.md)).

```text
domains/
├── ingestion/
│   ├── extract/      # Rust: feed download, routing engine and H3 (access), real-time poller
│   └── transform/    # Python: Bronze to Silver, network, reachability, experiments
├── api/              # FastAPI: read-only timetables, access files, routing queries
└── web/              # SvelteKit: Network, Analysis, Delays, Access
docs/
├── architecture/     # ADRs and C4 diagrams
├── design/           # How each component works
├── research/         # Findings, with method and limits
└── roadmap/          # Phases, sprint specs and reports
```

---

## Data and credits

Timetables from [opentransportdata.swiss](https://opentransportdata.swiss) under its [terms of use](https://opentransportdata.swiss/en/terms-of-use/). Water and borders © OpenStreetMap contributors, ODbL. Hexagons use Uber's [H3](https://h3geo.org) grid through the [`h3o`](https://github.com/HydroniumLabs/h3o) crate.

## Related work

- **go-event-lab:** concurrency and event-driven architecture experiments in Go
- **Lakehouse Engineering Lab:** analytical platform patterns

Both test ideas that may later feed this platform, and are kept separate from it on purpose.

## Author

Built by [Shreyas Agarwal](https://agarwal.systems), data and systems engineer. Before software, he modelled how ecological networks collapse at ETH Zürich; this project asks the same question of transit. [LinkedIn](https://www.linkedin.com/in/shreyasagarwal01/) · [shreyas@agarwal.systems](mailto:shreyas@agarwal.systems)

## Licence

[Apache 2.0](LICENSE).
