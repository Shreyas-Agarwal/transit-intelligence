# Architecture Overview

What exists today, and what is planned next. Decisions and their reasons are in the
[ADR index](architecture/adr/README.md).

## Built

```mermaid
graph LR
    CKAN([opentransportdata.swiss<br/>static GTFS]) --> DL[ckan downloader<br/>Rust]
    DL --> Bronze[(Bronze<br/>raw Parquet)]
    Bronze --> TF[transform<br/>Python, Polars]
    TF --> Silver[(Silver<br/>typed tables, station graph,<br/>edge geometry, diagnostics)]
    Silver --> Export[web export<br/>Parquet]
    Export --> Web[SvelteKit static site<br/>MapLibre, DuckDB WASM,<br/>simulation in web workers]
    Silver --> Cascade[delay experiments<br/>Python] --> Export
    Silver --> API[API<br/>FastAPI, Polars]
    API -->|/api| Web
```

The pipeline runs locally as batch processes over files. The network, analysis and delay pages read
exported files in the browser; comparing two days and animating one ask a
read-only API ([ADR 0019](architecture/adr/0019-comparison-api.md)). No database server is involved
([ADR 0014](architecture/adr/0014-local-first-durable-state-gtfs-static-downloader.md)).

| Part | Where | Reference |
| --- | --- | --- |
| Static downloader | `domains/ingestion/extract/ckan` | [DD-001](design/DD-001-gtfs-static-downloader.md) |
| Silver transform and network model | `domains/ingestion/transform` | [README](../domains/ingestion/transform/README.md), ADRs 0015–0017 |
| Network resilience | `domains/ingestion/transform`, `domains/web` | [design](design/network-resilience.md) |
| Delay cascades | `domains/ingestion/transform`, `domains/web` | [design](design/delay-cascade.md) |
| Web app | `domains/web` | [README](../domains/web/README.md) |
| API | `domains/api` | [README](../domains/api/README.md), ADR 0019 |
| Real-time poller (not yet verified, no tests) | `domains/ingestion/extract/realtime` | [ADR 0007](architecture/adr/0007-ingest-swiss-gtfs-rt-datasets-via-30s-polling.md), [ADR 0008](architecture/adr/0008-redpanda-as-immutable-snapshot-ledger.md) |
| Service alerts (stub) | `domains/ingestion/extract/service-alerts` | none |

## Planned

Next is national scale: Silver for the whole Swiss network, with a city chosen as a view of it
rather than built by the pipeline ([December 2026 roadmap rebaseline](roadmap/rebaseline-2026-12.md)).
The real-time path below is still the goal, and is deferred until that is done.

```mermaid
graph LR
    Silver[(Silver)] --> Web[web app]
    RT([GTFS-RT]) --> Poller[realtime poller] --> RP[(Redpanda)]
    RP --> Join[join service<br/>language undecided]
    Silver --> Join
    Join -->|live updates| Web
```

## Component diagrams

The downloader and the poller have [C4 diagrams](architecture/c4/ingestion/README.md).
