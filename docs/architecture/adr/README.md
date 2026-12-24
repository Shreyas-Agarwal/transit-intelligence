# Architecture Decision Records

## What belongs here

An ADR records **a decision that has been taken** and that constrains later work: what was decided,
why, and what it costs. It is not the place for:

| Instead of an ADR | Write |
| --- | --- |
| How something built works | a design document in `docs/design/` |
| An option still being weighed | a proposal in the pull request or sprint spec; an ADR once chosen |
| Findings from data or experiments | `docs/research/` |
| How to run or operate something | `docs/runbooks/` |

`Proposed` is a short-lived state: an ADR is accepted or removed before the work after it is
planned. When a decision stops being in force, delete the file and add it to the retired table.
Numbers are never reused.

## In force

| ADR | Decision | Status |
| --- | --- | --- |
| [0005](0005-ai-assisted-development-governance.md) | Human review of AI-assisted work | Accepted |
| [0007](0007-ingest-swiss-gtfs-rt-datasets-via-30s-polling.md) | Poll the Swiss GTFS-RT feed every 30 s | Accepted |
| [0008](0008-redpanda-as-immutable-snapshot-ledger.md) | Redpanda as the snapshot ledger | Accepted |
| [0011](0011-gtfs-static-preprocessing-and-zurich-subset-strategy.md) | Zurich subset of the static feed | Replaced by 0021 |
| [0012](0012-browser-local-self-service-analytics-studio.md) | Browser-local static analytics | Accepted |
| [0013](0013-adopt-polyglot-domain-driven-monorepo-architecture.md) | Domain-first monorepo and languages | Accepted |
| [0014](0014-local-first-durable-state-gtfs-static-downloader.md) | Local-first static downloader | Accepted |
| [0015](0015-transit-network-representation-and-silver-data-contract.md) | Network model and Silver data contract | Accepted, amended by 0021 and 0023 |
| [0016](0016-silver-reliability-model.md) | Silver reliability model | Accepted, amended by 0021 and 0023 |
| [0017](0017-edge-geometry.md) | Edge geometry | Accepted |
| [0018](0018-web-application-and-map-context.md) | Web app, its dependencies and map context data | Accepted |
| [0019](0019-comparison-api.md) | FastAPI service that compares timetables | Accepted, amended by 0020 |
| [0020](0020-static-published-dataset.md) | Static published data for the public site | Accepted |
| [0021](0021-region-free-national-silver.md) | Region-free national Silver, source namespace, partitioned `stop_times` | Accepted |
| [0022](0022-journey-patterns.md) | Journey patterns as canonical Silver | Accepted |
| [0023](0023-city-list-and-city-view.md) | City list and city view | Accepted |
| [0024](0024-routing-engine.md) | Routing engine for reachability | Accepted |
| [0025](0025-disruption-model.md) | Disruption model for closures | Accepted |

## Retired

Removed on 2026-12-13. Read one with `git log --diff-filter=D -p -- docs/architecture/adr/`.

| ADR | Was | Why it was retired |
| --- | --- | --- |
| 0001 | pnpm and Turborepo monorepo | Replaced by 0013 |
| 0002 | TypeScript across the stack | Replaced by 0010, then 0013 |
| 0003 | Redis Streams, Redpanda later | Replaced by 0008 |
| 0004 | PostgreSQL, DuckDB and ClickHouse | Never built |
| 0006 | DuckDB inside Node services | Never built; 0012 covers static analytics |
| 0009 | Fastify as the backend | Never built; 0013 leaves the API language open |
| 0010 | TypeScript and Python split | Replaced by 0013 |
