# ingestion.transform

Bronze → Silver transform pipeline for GTFS static snapshots. Plain Python +
Polars — no DuckDB, no SQLMesh; this stage doesn't need a DAG engine or a
tabular query planner, just per-snapshot dataframe checks and Parquet writes.

## What this is

One transformation pipeline (`transform_snapshot`, in `pipeline.py`), run
against whichever snapshots an execution mode supplies (`snapshots.py`):

* **`latest`** (default) — the single Bronze snapshot `data/bronze/static/latest`
  points at. Normal operation.
* **`replay`** — every retained Bronze snapshot, oldest first. Historical
  reconstruction / static-evolution analysis.

`transform_snapshot` doesn't know which mode invoked it — mode only decides
*which* snapshots get supplied, never *how* a snapshot is transformed. Adding
a new execution policy (a specific version, a range, since-version, ...) means
adding a new iterator, not touching the pipeline.

For each snapshot, `transform_snapshot`:

1. Loads every Parquet table the Bronze snapshot contains (`pipeline.py`).
2. Validates them — design doc Tier 2: required columns, row-count sanity,
   referential integrity (`validate.py`). A snapshot that
   fails validation stops here: no Silver output is written for it.
3. Derives the Zurich operational subset per ADR 0011 (`subset.py` — ported
   from `domains/gtfs_s/scripts/transit_subset/subset_builder.py`, which is
   unchanged and still there) and publishes every artifact to
   `data/silver/static/<version>/`, advancing `latest` (`silver_paths.py`) —
   the same directory-per-version + `latest`-symlink convention Bronze uses.
4. Derives the canonical transit graph (`graph.py`, see below) from that
   *same* snapshot's tables and publishes it to
   `data/silver/graph/<version>/`, advancing its own `latest`
   (`silver_paths.py:graph_root`) — same layout, separate root. This step is
   isolated from step 3: if graph construction or publishing fails, the
   already-written static Silver output is unaffected, and
   `data/silver/graph/latest` is simply left pointing at whatever it pointed
   at before (see `TransformResult.graph_path`/`.graph_row_counts`, both
   `None` on graph failure).

It has no knowledge of loading, SCD Type 2 persistence, PostgreSQL, or any
other downstream consumer — that's out of scope for this stage.

### The Silver data contract

Everything below is governed by [ADR 0015](../../../docs/architecture/adr/0015-transit-network-representation-and-silver-data-contract.md)
(contract version `2`, written to every output's `contract.json`). In brief:

* **Typed** (`contract.py`). Bronze is raw strings; Silver has `Float64` coordinates,
  `Date`s, `Boolean` weekday flags, small ints, and GTFS times as `Int32` **seconds since
  the service-day start** in `*_secs` columns (hours may exceed 24, so never a clock time).
* **Strict on structure, tolerant on content.** A missing required column, duplicate primary
  key or broken core foreign key rejects the snapshot. A row with an unparseable *required*
  value is **quarantined** (raw copy under `quarantine/`, counted; the snapshot is rejected
  only above 0.1% of a table). Unparseable optional values become null; dangling
  `transfers`/`frequencies` references are ignored. Every tolerated defect is listed in
  `contract.json` (`warnings`, `diagnostics`) — nothing is dropped silently.
* **Identifiers** (`ids.py`). Natural GTFS ids (`stop_id`, `trip_id`, `route_id`, `didok`)
  are never rewritten — GTFS-RT refers to them. Derived 53-bit keys sit beside them:
  `stop_key`, `station_key`, `line_key`, `edge_key` (BLAKE2b, pinned by tests, collision-checked).
* **Boundary** (`subset.py:ZurichConfig`): a coordinate bounding box, not a name prefix.

### Silver artifacts (`data/silver/static/<version>/`)

`stops` is a fact table (every Bronze stop kept, tagged `stop_type` = `internal` /
`boundary` / `external`, plus `station_id`, `station_key`, `stop_key`). The rest is the
region's slice.

```text
stops  stations  internal_stops                    stop_times  internal_stop_times  crossing_stop_times
trips  trip_ids  internal_trips  crossing_trips    routes (+mode, line_key)  internal_/crossing_/mixed_routes
service_days     calendar* calendar_dates*  agencies*  frequencies*     contract.json   quarantine/*
```

\* only if the Bronze snapshot had that table. `service_days` is `(service_id, date)` for every
date a region-touching service runs (`calendar` + `calendar_dates` exceptions expanded,
`service_calendar.py`).

### The transit network (`data/silver/graph/<version>/`)

Built by `graph.py` from the same snapshot (same versioned + `latest` layout, always derived
from the version being processed). The canonical model is the **station graph**:

```text
nodes.parquet               one row per non-external station (id, key, name, lat/lon, type, n_stops)
edges.parquet               directed (source_station, target_station, mode): trip/route/line counts,
                            avg_daily_trips, mean_runtime_s, distance_m, edge_key
edge_weights.parquet        (edge_key, dow 1-7, band, trips_per_day, implied_average_headway_min)
transfer_edges.parquet      walking links between different stations (min_transfer_time_s)
node_metrics.parquet        degree, strength, PageRank, betweenness, connected components
busiest_corridors.parquet   top 200 station pairs by average daily trips
contract.json               contract version, boundary, row counts, diagnostics, warnings
```

* **Station roll-up** (`stations.py`): `station_id = coalesce(didok, parent_station, stop_id)`.
  A hop between two platforms of one station is not an edge.
* **No invented links**: a trip with an unusable `stop_sequence`, or one sequence number naming
  two stops, contributes no edges (`broken_sequence_trips` in `diagnostics`).
* **Bounded**: an edge is kept only when both ends are non-`external`. Edges come from the
  *full* nationwide `stop_times`, not the region-only subset, so trips that enter and leave the
  region repeatedly, and boundary-to-boundary hops, are counted correctly.
* **Weights** (`edge_weights`): for each `(edge, weekday, time band)`, the average number of trips
  per day over the service calendar — Σ over services of trips × the dates that service runs
  that weekday ÷ the dates of that weekday with any service. Bands by source departure hour:
  `night` 0–6, `am_peak` 6–9, `midday` 9–16, `pm_peak` 16–19, `evening` 19–24; headway is
  band minutes ÷ trips per day: a service intensity, not the interval between departures.
* **Analytics** (`analytics.py`): degrees, PageRank, weak/strong components, shortest-path
  validation on deterministic samples (edges are one hop; triangle inequality), and betweenness
  (exact up to 2,000 stations, a deterministic pivot sample above — recorded in `diagnostics`).

## Running it

```bash
uv sync

uv run python -m ingestion.transform            # latest, default
uv run python -m ingestion.transform latest
uv run python -m ingestion.transform replay
uv run python -m ingestion.transform --version gtfs_fp2026_20260801   # one specific snapshot

# How did the region's timetable change between two transformed snapshots?
uv run python -m ingestion.transform.compare gtfs_fp2026_20260801 gtfs_fp2026_20261210
uv run python -m ingestion.transform.compare first last
```

`compare` (`compare.py`) writes `data/silver/compare/<old>__<new>/` — a `report.md`, a
`summary.json` and Parquet tables of every changed station, line, edge and trip, plus daily
service volume over the dates both timetables cover. Both snapshots must be transformed under
the same contract/boundary first.

Exit code is non-zero if any processed snapshot failed validation.

## Python API

```python
from ingestion import transform

results = transform.run(mode="latest")  # or mode="replay"
for r in results:
    if not r.validation.passed:
        print(r.snapshot.version, r.validation.failures)
    else:
        print(r.snapshot.version, "->", r.silver_path, r.artifact_row_counts)
        if r.graph_path is not None:
            print(r.snapshot.version, "-> graph ->", r.graph_path, r.graph_row_counts)
```

`graph_path`/`graph_row_counts` are `None` whenever `validation.passed` is
`False` (no snapshot to build a graph from), and also — independently — if
graph construction or publishing itself failed for an otherwise-valid
snapshot; the static Silver fields above are unaffected either way.

## Configuration

* `GTFS_S_RAW_DIR` — where Bronze snapshots are read from. Defaults to
  `<repo_root>/data/bronze/static`, same as the Rust `ckan` downloader
  (`domains/ingestion/extract/ckan/src/config.rs`).
* `GTFS_S_SILVER_DIR` — where Silver static snapshots are written. Defaults
  to `<repo_root>/data/silver/static`.
* `GTFS_S_SILVER_GRAPH_DIR` — where Silver graph snapshots are written.
  Defaults to `<repo_root>/data/silver/graph`.

## Memory budget

The nationwide feed is large — `stop_times` ~50M rows, `calendar_dates` ~9.4M,
`trips` ~3M, every column a string — so the pipeline is built to run in about
**3 GB**, not to load the feed into memory:

* Tables are `scan_parquet` `LazyFrame`s (`pipeline._load_tables`), never read up
  front; each stage reads only the columns it needs and collects with the
  streaming engine. Loading everything eagerly peaks above 7 GB before any work.
* `subset.py` derives the internal/crossing `stop_times` from the already
  filtered Zurich `stop_times`, not by rescanning the nationwide table.
* `graph.py` builds edges one `trip_id` hash bucket at a time
  (`N_BUCKETS = 16`). A trip's rows all land in one bucket, so consecutive-stop
  pairing is exact; sorting all ~50M rows at once needs ~7-8 GB.
* `pipeline.py` drops the Silver artifact frames after writing them, before
  graph construction.

Measured on the 2026-12-10 feed: ~16 s wall, ~3.1 GiB peak RSS. To verify after
changing any of this, run under a hard cap so an overrun kills only the
process, not your desktop:

```bash
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 \
  uv run python -m ingestion.transform latest
```
