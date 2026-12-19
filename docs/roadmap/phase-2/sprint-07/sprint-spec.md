# Sprint 07 Specification

## Sprint Information

* **Period:** 14/12/2026 – 03/01/2027 (three weeks, covering the holidays)
* **Phase:** 2, Switzerland
* **Theme:** One national network, Zurich as its first view
* **Branch:** one branch and one PR per objective
* **Prerequisite:** Phase 1 closed and tagged `v1.0.0`; the decisions below made.

---

## Sprint Goal

Replace the Zurich subset with a national, region-free Silver layer, and get today's Zurich back as a view of it:

```text
Contract 4 foundations (source namespace, partitioned national Silver)
    ↓
Journey patterns
    ↓
National network
    ↓
City list and city view
    ↓
API and web on contract 4, Zurich parity
```

At the end of the sprint the site does what it does at `v1.0.0`, but reads a national model through a city view. The city selector, more cities and national analytics are Sprint 08: this sprint changes the foundation underneath a working product without breaking it.

---

## Background

At `v1.0.0` the region is built into Silver: `subset.py` applies the `ZurichConfig` bounding box, `geographic_scope` and `network_relation` are columns on `stops`, suitability counts hubs within the region, and the boundary is part of the configuration hash. Derived keys hash `kind` and the natural key without a source namespace, and both the Rust downloader and the transform write under `data/bronze/static`.

The 13/12/2026 feed has 49.75 M `stop_times` rows, 3.05 M trips and 103,630 distinct stop patterns. Grouping every trip into a pattern took 6 seconds under the 3 GB cap, with the same trip-bucket method `graph.py` uses. Batch processing fits the budget; what does not is holding the national `stop_times` in memory, which `subset.py` does today.

---

## Decisions Required Before Starting

| Decision | Recommendation |
| --- | --- |
| Value of `source_id` for the Swiss feed | `ch-opentransportdata`: the publisher, not the country, since a country can have several feeds |
| Bronze path migration | Move the retained snapshots to `data/bronze/<source_id>/static/` with a one-off script; the Rust downloader writes there from then on |
| Pattern grain | Platform (`stop_id`), as agreed; station patterns are derivable from it |
| Pattern identity | `pattern_key` is a compact form of the ordered `stop_id` list within one snapshot, like `stop_key`; no identity across snapshots yet, because platform ids are reassigned between feeds |
| Where a trip's times live | A `trip_times` table: one row per trip, with its arrival and departure seconds as lists aligned to its pattern |
| Partitioning of `stop_times` | By trip bucket, the same hash as `graph.py`; bucket count fixed in the contract |
| Format of the city list | TOML, read with the standard library's `tomllib`: no new dependency |
| City boundaries this sprint | Bounding boxes; the format allows a GeoJSON polygon, which Sprint 08 starts using |
| Silver retention | Keep contract 3 outputs until parity is shown, then delete them; measure the disk cost of a national snapshot before reprocessing all nine |

---

## Objectives

Each objective ships as its own PR, with `make ci` passing from `domains/ingestion/` (and the API and web domains where touched).

### Objective 1 – Contract 4 Foundations

* `source_id` becomes part of derived-key encoding (`stable_key`) and of Bronze, Silver and diagnostics paths, in the Rust downloader and the transform.
* The region leaves Silver: no `geographic_scope` or `network_relation` on `stops`, no boundary in the configuration hash, no `ZurichConfig` in the pipeline.
* National typed tables are written by streaming; `stop_times` is written partitioned by trip bucket. `subset.py` is retired.
* National acceptance: the ADR 0016 reject limits and invariants applied to the whole feed, as today.
* A full national run under the 3 GB cap, with peak memory recorded.

**Deliverable:** contract 4 Silver for the latest snapshot, and an ADR for the region-free contract, the source namespace and the partitioned layout, replacing ADR 0011 and amending ADRs 0015 and 0016.

### Objective 2 – Journey Patterns

* `patterns` (one row per pattern), `pattern_stops` (pattern, position, `stop_id`), and `trip_times` (trip, pattern, arrival and departure lists).
* Trips with a broken sequence (ADR 0016) get no pattern and are counted, as they get no edges today.
* A test that rebuilds every trip's ordered stops and times from patterns and `trip_times` and compares them with `stop_times`, on fixtures and on the national feed.

**Deliverable:** the pattern tables, and an ADR for journey patterns as canonical Silver.

### Objective 3 – National Network

* Stations, edges, edge weights and transfer edges for the whole country, from the same rules as today (ADR 0015) without the `external` cut.
* Station-level suitability for network construction judged nationally; hubs are the busiest stations in the country.
* National graph analytics are out of scope here (Sprint 08), apart from a connected-components count used as a sanity check.

**Deliverable:** the national graph artifacts, with their counts in the closure report.

### Objective 4 – City List and City View

* `cities.toml` under version control: id, name, country, source and a boundary (bounding box now, polygon allowed). Zurich uses today's box, so its view can be compared with `v1.0.0`.
* One view function, shared by the export and the API: given a city and a snapshot, it derives inside stations, boundary stations and edges, the city's trips per day via `pattern_stops`, hubs, per-city suitability (ADR 0016 section 7), `node_metrics` with exact betweenness, and busiest corridors.
* Results cached on disk per city and snapshot, written atomically like Silver.

**Deliverable:** the city list with Zurich, and the view with its tests.

### Objective 5 – API and Web on Contract 4, Zurich Parity

* `export_web` takes a city and writes from its view; the web app reads it unchanged apart from contract fields.
* The API's day of trips and the timetable comparer (ADR 0019) take a city, and read through patterns rather than the Zurich subset.
* **Parity check** on the 13/12/2026 snapshot: the Zurich view and the `v1.0.0` Zurich output have the same stations, edges, edge weights and trips per day, or every difference is explained in the closure report.

**Deliverable:** the site running on contract 4, with the parity report.

### Objective 6 – Direction on the Map

The graph keeps the two directions of a link as separate edges, but the map draws one line per station pair and mode, weighted by the busier direction. The trips of each direction show only in the hover. 308 of the 3,848 busy pairs in the Zürich view differ by more than 25% between their directions, and 464 of its 4,808 edges have no reverse.

* Decide how the map shows direction: the two directions side by side, an arrow or a one-way mark, or a choice of direction in the filters. Record it in the design docs before building it.
* The map's weights and the hover use the same direction rule.

**Deliverable:** direction visible on the map, for every published city.

---

## Scope and Risk

Six objectives that change the foundation in one sprint is a lot. The parity check is what makes it safe: a working product before and after.

* **Committed:** Objectives 1 and 2. They are the foundation, and everything in Phase 2 depends on them.
* **Committed, with risk:** Objective 3. The rules exist; the risk is memory and run time on the national edge weights.
* **Stretch:** Objectives 4, 5 and 6. If they slip, `main` keeps contract 3 and the site stays at `v1.0.0` until they land. Contract 4 work stays on its branches rather than leaving `main` with a pipeline the site cannot read.

The order follows the dependencies and is not reshuffled to fit the dates. A slip is recorded in this spec when it happens, not in a carryover note afterwards.

---

## Out of Scope

The city selector in the web app, cities other than Zurich, OpenStreetMap or swisstopo polygons, national graph analytics (betweenness, gateways, cuts), the operator and tariff-network mapping, a national map view, real time. Deployment is no longer out of scope ([ADR 0020](../../../architecture/adr/0020-static-published-dataset.md)).

These are planned for Sprint 08: the city selector, polygon boundaries and the first other Swiss cities, national analytics, how Zurich connects to the rest of the country, and the operator mapping.

---

## Success Criteria

* Each objective's PR passes `make ci`, with updated docs and an accepted ADR where one is required.
* A full national run completes under the 3 GB cap, with peak memory and run time recorded.
* Every trip's stops and times rebuild exactly from patterns and `trip_times`.
* The national graph has one node per station and one edge per station pair and mode, checked by tests.
* The Zurich view matches the `v1.0.0` Zurich output on the parity check, or each difference is explained.
* The site runs locally on contract 4 with the same behaviour as `v1.0.0`.
