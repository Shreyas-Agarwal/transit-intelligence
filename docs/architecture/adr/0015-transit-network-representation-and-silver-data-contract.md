# ADR 0015: Transit Network Representation and the Silver Data Contract

## Status

Accepted

## Date

2026-12-13

## Related

* [ADR 0011](0011-gtfs-static-preprocessing-and-zurich-subset-strategy.md) — Zurich subset (this ADR replaces its name-prefix boundary)
* [ADR 0012](0012-browser-local-self-service-analytics-studio.md) — browser-local consumption of these artifacts
* [ADR 0014](0014-local-first-durable-state-gtfs-static-downloader.md) — Bronze layout this builds on
* Sprint 05 Objective 3 (the "network representation" ADR; numbered 0015 because 0014 was already taken)
* [Transit semantic model](../../design/transit-semantic-model.md), [profiling](../../research/gtfs-analytical-profiling.md)

## Context

The Silver layer is the base everything else reads: the network model, the weighted map, the
scheduled-vehicle animation and — decisively — the GTFS-RT join, where live delays and positions
arrive as references to *our* trips and stops. Until now Silver was Bronze with a filter: every
column a string, a stop-name prefix as the region boundary, a graph at platform grain with counts
only, and no calendar. Profiling the real nationwide feed (49.8 M `stop_times`, 107,858 stops)
showed why that cannot stand:

* times exceed 24:00:00 (20,309 zone trips cross midnight) and route types are the *extended*
  100–1700 set;
* a station is exact (`didok` on all stops, every platform has a parent), so one-dot-per-station
  is a join, not a guess;
* `route_id` embeds the timetable year and platform ids are reassigned between feeds, so neither
  is a stable identity across versions;
* the name prefix "Zürich" includes the airport but a city bounding box does not;
* loading the tables eagerly needs >9 GB.

## Decision

### 1. The canonical network is the station graph

* **Node:** a non-`external` station (platforms rolled up by `coalesce(didok, parent_station, stop_id)`).
* **Edge:** directed, one per `(source_station, target_station, mode)`, from consecutive
  `stop_sequence` pairs of every trip. Order is authoritative; nothing is inferred from geometry.
  A hop within one station is not an edge; a hop touching an `external` station is dropped.
* **Weights:** average trips per day for each `(edge, ISO weekday, time band)` over the service
  calendar, plus implied headway; feed-wide trip/route/line counts, mean scheduled runtime and
  great-circle distance on the edge itself.
* **Transfers:** walking links between *different* stations, from the feed's `transfers` table.

The stop graph is not lost — `stops`/`stop_times` keep platform grain — and the route graph is
deferred (it is derivable from edges + lines). A station graph is chosen because the map and
the weighting want one dot per place, and `didok` makes the roll-up exact.

### 2. Silver is typed (contract version 2)

Casting happens in one module (`contract.py`), at the Bronze → Silver boundary; Bronze stays raw
strings so it can always be replayed. GTFS times become `Int32` **seconds since the service-day
start** (never clock times) in `*_secs` columns; dates `Date`; weekday flags `Boolean`; coordinates
`Float64`; small enums `Int8/Int16`.

### 3. Strict on structure, tolerant on content

| Situation | Behaviour |
| --- | --- |
| Missing required column, duplicate primary key, broken core foreign key | **Reject the snapshot** |
| A row's *required* typed value is unparseable | **Quarantine** the row (kept raw under `quarantine/`, counted) — reject only above 0.1% of a table |
| An *optional* value is unparseable | Null it; counted as a warning |
| Dangling `transfers`/`frequencies` references, service without calendar entry | Ignore the row; warning |
| Unknown columns / tables, absent optional tables | Pass through / skip |
| Duplicate `(trip_id, stop_sequence)`, negative runtimes | De-duplicate / null; counted in `diagnostics` |

Nothing is dropped or nulled silently: every tolerated defect is in `contract.json`
(`warnings`, `diagnostics`) beside the data.

### 4. Identifier policy

* **Natural keys are kept untouched** — `stop_id`, `trip_id`, `route_id`, `didok`. GTFS-RT
  references exactly these, so the realtime join depends on them never being rewritten.
* **Derived keys** (`stop_key`, `station_key`, `line_key`, `edge_key`) are 53-bit integers —
  BLAKE2b (8-byte digest, masked) over `kind` + the natural key. 53 bits keeps them exact in
  JavaScript numbers and signed `Int64` Parquet. The algorithm is fixed and pinned by tests; it is
  deliberately **not** Polars' `hash()`, which is not stable across versions. Collisions fail loudly.
* `line_key` (agency + public short name + type) is the identity of a line across timetable
  years; `station_id`/`station_key` are stable across feeds; `route_id` and platform ids are not.

### 5. The boundary is a coordinate test (default: bounding box)

`internal` = inside a lat/lon box (default 47.32–47.46, 8.44–8.63: city, airport, inner
agglomeration). `boundary`/`external` still derive from trip adjacency. **This is a default, not a
decision** — see Open decisions.

### 6. The service calendar is first-class

`calendar` + `calendar_dates` are expanded (type 1 adds, type 2 removes) into `service_days`
`(service_id, date)`: what the weights and the animation both join against.

### 7. Operating constraints

The pipeline runs in ~3 GB on the nationwide feed (lazy scans, filter-then-type, `trip_id`
hash-bucketed edge construction, chunked scans), verified under a hard cgroup cap. Timetable
change is measured by `compare.py` over two transformed snapshots.

## Consequences

* The realtime stage can match `trip_id`/`stop_id` directly, and map them to stations/edges via
  stored keys — no schema change needed then.
* Silver column names change (`arrival_time` → `arrival_secs`, …). Contract version `2` is written
  to every output's `contract.json`; consumers must check it.
* The graph is smaller and meaningful (1,580 stations, 4,808 edges in the zone vs 4,434 platform
  nodes before) and now carries time structure.
* Betweenness is exact up to 2,000 stations and a deterministic pivot sample above (reported in
  `diagnostics`); the Sprint 05 spec lists betweenness as excluded, it is kept as a cheap extra.
* More Silver artifacts to keep in sync (stations, service_days, edge_weights, transfer_edges,
  node_metrics, busiest_corridors, quarantine).

## Alternatives considered

* **Stop-level graph as canonical** — keeps platform noise (≈3 nodes per station) on the map.
* **Replace natural ids with hashes** — breaks the GTFS-RT join; rejected.
* **Fail the snapshot on any unparseable value** — one bad row in 50 M would block ingestion.
* **Polars `hash()` for keys** — unstable across versions; rejected.
* **DuckDB/SQL for the pipeline** — works, but a second engine for one stage; Polars kept.

## Open decisions

1. **The boundary.** A box includes neighbouring municipalities and cannot express the city
   limit; the airport only fits a box that also admits ~1,000 neighbours. City polygon, canton,
   or the box? A polygon needs a boundary dataset (a new data source) and likely an ADR.
2. **Geometry** between stations: straight lines first (no `shapes.txt` in the feed), OSM
   map-matching later.
3. **Operator grouping** table (e.g. the two *Aargau Verkehr AG* ids).
