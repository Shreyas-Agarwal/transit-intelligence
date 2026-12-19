# Transit Intelligence

Real-time observability and operational analytics for public transportation networks.

> **Version 1.2.0**, live at [transit.agarwal.systems](https://transit.agarwal.systems). Phase 1 is delivered: the download, the network model, the map, the timetable comparer and the scheduled-vehicle animation run end to end on one machine. A network weak-point analysis and a delay cascade simulation have been added since. See [Running Locally](#running-locally) and [Development Status](#development-status).

Transit Intelligence models a transit network as a temporal graph driven by immutable event streams, exposing how delays, congestion, and instability propagate across the network as they happen.

Real-time operation is still the goal. Today the platform works from scheduled timetables (static GTFS) for Zürich. The next phase runs the same pipeline over all of Switzerland and lets you choose a city, to show that the code generalises before live GTFS-RT data is added. See [Current Direction](#current-direction).

---

## Why Transit Intelligence

Most transit software is built for passengers: journey planning, ETAs, ticketing. Very little software is built for the network itself.

Public transit systems are tightly coupled. A single delayed tram doesn't stay isolated — it propagates: platforms crowd, signal priorities shift, following vehicles slip, transfers break, and the disruption spreads outward through the network. Operators and engineers studying this behavior have had no equivalent of the observability tooling that exists for distributed software systems — no event timeline, no replay, no propagation graph, no reliability metrics.

Transit Intelligence treats a transit network the way modern infrastructure treats a distributed system: as a set of observable, replayable services. It answers questions standard transit apps don't ask — which routes are unstable, which stations bottleneck the network, how far a single delay travels before it dissipates, and how quickly the system recovers.

---

## Current Direction

Real-time GTFS-RT for one city and static GTFS for many cities exercise different things, and the order between them is deliberate.

- **Both** need the same data engineering and network science: a typed, validated model of stations, connections and timetables.
- **Many cities, static** test what one city cannot: whether the data model is standard enough to take feeds from different publishers and countries, and whether the architecture is reusable without city-specific forks. It needs little infrastructure: batch jobs over files.
- **One city, real time** adds what schedules cannot: observed operations next to planned ones, dynamic network behaviour, and distributed-systems work. It also adds standing infrastructure (a continuous poller, an event ledger, a join service) that is harder to run and to deploy.

Generalising first means real time later joins onto a model that already works for many networks, not one shaped around Zürich. Delay cascades can be studied on the scheduled timetable in the meantime, at platform level. The reasoning and the new phase order are in the [December 2026 roadmap rebaseline](docs/roadmap/rebaseline-2026-12.md).

---

## Philosophy

Transit Intelligence treats operational state as a derived consequence of immutable events rather than mutable application state. This architecture enables deterministic replay, historical reconstruction, and consistent operational analytics across evolving transit networks.

---

## Core Concepts

Transit Intelligence models a transit network as a distributed operational system, built around a small set of concepts:

- Vehicles emit immutable operational events.
- Events produce derived operational state.
- State updates modify a temporal transit graph.
- Analytics operate on graph evolution rather than raw telemetry.
- Historical replay reconstructs prior network conditions from event history.

---

## Platform Capabilities

**Real-Time Operational Map** — Live vehicle positions, active delays, and network hotspots as they occur.

**Delay Propagation Visualization** — Traces how an individual delay event affects connected segments, transfers, and downstream schedules, rather than reporting it as an isolated incident.

**Reliability Metrics** — Continuously computed route health, congestion pressure, network fragility, and recovery efficiency.

**Historical Replay** — Reconstructs and replays past network states, including rush hours, weather disruptions, and major public events.

**Temporal Graph Engine** — Represents the network as a time-dependent weighted graph, with edge weights driven by live delay, congestion, and traversal variance.

---

## System Architecture

Today the platform runs on one machine. A Rust downloader collects the static feed, a Python
transform turns it into a typed network model on disk, a read-only API serves timetables from it,
and a SvelteKit site shows the map, the comparer, the animation, the weak-point analysis and the delay cascades. The real-time path is designed
but deferred. [ARCHITECTURE.md](docs/ARCHITECTURE.md) shows what is built and what is planned.

## Technology Stack

| Layer | Technology | State |
| --- | --- | --- |
| Acquisition | Rust | In use |
| Transformation and network model | Python, Polars, Parquet | In use |
| API | Python, FastAPI, Polars | In use |
| Frontend | SvelteKit, TypeScript, MapLibre GL, DuckDB WASM | In use |
| Real-time ledger | Redpanda | Poller written, not verified; deferred |
| Live join service | Undecided | Planned; deferred |

Decisions are recorded in the [Architecture Decision Records](docs/architecture/adr/README.md).

---

## Deployment Targets

Transit Intelligence is designed for:

- Public transit operators
- Smart city platforms
- Mobility researchers
- Urban planning organizations
- Transportation control centers

---

## Project Structure

Per ADR 0013 (domain-first workspace organization), the repository is organized around bounded
contexts, not languages: each domain owns its manifests and is built and tested from its own
directory.

```text
transit-intelligence/
├── domains/
│   ├── ingestion/
│   │   ├── extract/        # Rust: ckan (static), realtime, service-alerts
│   │   └── transform/      # Python: Bronze to Silver, network model
│   ├── api/                # Python: read-only API over Silver timetables
│   └── web/                # SvelteKit: home page, network map, comparer, animation, analysis, delays
├── docs/
│   ├── architecture/       # ADRs and C4 diagrams
│   ├── design/             # How components work
│   ├── research/           # Findings from the data
│   ├── roadmap/            # Stage plan and sprint records
│   └── runbooks/           # How to run things
├── notebooks/              # Exploratory analysis
└── mise.toml               # Toolchain versions
```

---

## Running Locally

Install the toolchain in `mise.toml` (`mise install`), then from the repository root:

```bash
mise run ingestion:gtfs-static    # download the latest Swiss static feed into data/bronze
mise run ingestion:transform      # build Silver and the Zürich network; peaks at about 3 GB of memory
cd domains/ingestion/transform && uv run python -m ingestion.transform.export_web zurich \
  --out ../../web/static/data --facts ../../web/src/lib/facts.json && cd -
# for the Delays page, run the experiments first: see the transform README
mise dev                          # site and API together: http://localhost:5173
```

Each domain's README has more detail: [transform](domains/ingestion/transform/README.md), [API](domains/api/README.md), [web](domains/web/README.md).

---

## Deployment

The public site, `transit.agarwal.systems`, is a static build with a curated set of dates, made and
uploaded from the machine that holds the data: `mise run publish`. See
[ADR 0020](docs/architecture/adr/0020-static-published-dataset.md) and the
[web README](domains/web/README.md#deploy).

---

## Development Status

Transit Intelligence is at version 1.2.0: Phase 1 (Zürich) is delivered. The capabilities above describe the target; the table below is what works today.

The platform version follows the roadmap phase. Phase 2 will be 2.0.0, because it changes the Silver data contract. Package versions and the Silver contract version are versioned separately.

| Component | Status |
| --- | --- |
| Static feed download | Working |
| Silver transform and station network with edge geometry | Working |
| Web map and home page | Working locally |
| Timetable comparer on the network page | Working locally |
| Scheduled-vehicle animation | Working locally |
| [Network weak points and closures](docs/design/network-resilience.md) | Working locally |
| [Delay cascade simulation](docs/design/delay-cascade.md) | Working locally |
| Deployment | Static site on Vercel, published from a tagged commit |
| Real-time ingestion and join | Poller written, not verified; deferred |

Next is Phase 2: the whole Swiss network, with cities chosen as views of it. See the [roadmap](docs/roadmap/!readme.md).

---

## Documentation

- [ARCHITECTURE.md](docs/ARCHITECTURE.md): what is built and what is planned
- [Roadmap](docs/roadmap/!readme.md): phases, sprint records and the [December 2026 rebaseline](docs/roadmap/rebaseline-2026-12.md)
- [Architecture Decision Records](docs/architecture/adr/README.md): decisions in force, and retired ones
- [Runbooks](docs/runbooks/) — running and inspecting individual services in their current state
- [AGENTS.md](AGENTS.md) — guidelines for human-agent coordination in this repository

### Related Engineering Projects

This platform is supported by two independent engineering research repositories:

- **go-event-lab** — software architecture and distributed systems
- **Lakehouse Engineering Lab** — analytical platforms and modern data engineering

These repositories evaluate architectural alternatives that inform, but are intentionally decoupled from, Transit Intelligence itself.

---

## Future Platform Capabilities

- **Real-time observability** — live vehicle positions, delay propagation and replay, joined onto the generalised network model
- **National and multi-city networks** — all of Switzerland, then European, Indian and other networks, through one pipeline
- **Network history** — how a network and its scheduled services change between feed versions
- **Passenger pressure modeling** — inferred transfer pressure, station saturation, and recovery elasticity layered onto the existing operational graph
- **External system integration** — airport schedules and large-event calendars as upstream pressure sources for downstream congestion
- **Propagation and resilience research** — missed transfers and observed delays on top of the scheduled-timetable cascades, then cascading failure analysis, fragility scoring, and disruption simulation built on top of the observability layer

---

## Contributing

Contributions are welcome. Please review the architectural documentation in `docs/architecture/` and open ADRs in `docs/architecture/adr/` before proposing structural changes. See `AGENTS.md` for repository conventions.
