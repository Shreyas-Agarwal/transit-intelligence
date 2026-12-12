# Transit Intelligence

Real-time observability and operational analytics for public transportation networks.

> **Pre-1.0.** Core services are under active development and are not yet integrated end to end. The repository is public to support open discussion of the architecture and design — see [Development Status](#development-status) below before attempting to run it.

Transit Intelligence models a transit network as a temporal graph driven by immutable event streams, exposing how delays, congestion, and instability propagate across the network as they happen.

The platform targets live Swiss public transportation data, with Zürich as its primary deployment target. Today, ingestion runs against static GTFS datasets; live GTFS-RT integration is still ahead — see [Development Status](#development-status).

---

## Why Transit Intelligence

Most transit software is built for passengers: journey planning, ETAs, ticketing. Very little software is built for the network itself.

Public transit systems are tightly coupled. A single delayed tram doesn't stay isolated — it propagates: platforms crowd, signal priorities shift, following vehicles slip, transfers break, and the disruption spreads outward through the network. Operators and engineers studying this behavior have had no equivalent of the observability tooling that exists for distributed software systems — no event timeline, no replay, no propagation graph, no reliability metrics.

Transit Intelligence treats a transit network the way modern infrastructure treats a distributed system: as a set of observable, replayable services. It answers questions standard transit apps don't ask — which routes are unstable, which stations bottleneck the network, how far a single delay travels before it dissipates, and how quickly the system recovers.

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

Today the platform is a local batch pipeline: a Rust downloader collects the static feed and a
Python transform turns it into a typed network model on disk. A web front end and a real-time path
are next. [ARCHITECTURE.md](docs/ARCHITECTURE.md) shows what is built and what is planned.

## Technology Stack

| Layer | Technology | State |
| --- | --- | --- |
| Acquisition | Rust | In use |
| Transformation and network model | Python, Polars, Parquet | In use |
| Frontend | SvelteKit, TypeScript, MapLibre GL, DuckDB WASM | In progress |
| Real-time ledger | Redpanda | Poller written, not verified |
| Live join service | Undecided | Planned |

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
│   └── web/                # SvelteKit: home page and network map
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

## Development Status

Transit Intelligence is pre-1.0. The sections above describe the target architecture; the table below reflects what is actually implemented today.

| Component | Status |
| --- | --- |
| Static feed download | Working |
| Silver transform and station network with edge geometry | Working |
| Web map and home page | Working locally, not deployed |
| Timetable comparer on the network page | Working locally, not deployed |
| Scheduled-vehicle animation | Working locally, not deployed |
| Real-time ingestion and join | Poller written, not verified |

Real-time work comes next. `mise dev` starts the site and its API together.

This repository is public to support discussion and review of the architecture rather than to invite local deployment at this stage. The `ingestion` service can be run and inspected independently.

---

## Documentation

- [ARCHITECTURE.md](docs/ARCHITECTURE.md): what is built and what is planned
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

- **Multimodal network expansion** — intercity rail, regional rail, buses, and ferry routes alongside existing tram coverage
- **Passenger pressure modeling** — inferred transfer pressure, station saturation, and recovery elasticity layered onto the existing operational graph
- **External system integration** — airport schedules and large-event calendars as upstream pressure sources for downstream congestion
- **Cross-network portability** — architecture validation against additional transit topologies beyond the initial deployment
- **Propagation and resilience research** — cascading failure analysis, fragility scoring, and disruption simulation built on top of the observability layer

---

## Contributing

Contributions are welcome. Please review the architectural documentation in `docs/architecture/` and open ADRs in `docs/architecture/adr/` before proposing structural changes. See `AGENTS.md` for repository conventions.
