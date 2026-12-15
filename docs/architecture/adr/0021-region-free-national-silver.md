# ADR 0021: Region-Free National Silver, Source Namespace and Partitioned `stop_times`

## Status

Accepted. Replaces [ADR 0011](0011-gtfs-static-preprocessing-and-zurich-subset-strategy.md); amends
[ADR 0015](0015-transit-network-representation-and-silver-data-contract.md) and
[ADR 0016](0016-silver-reliability-model.md). Silver contract version 4.

## Date

15/12/2026

## Related

* [Roadmap rebaseline, December 2026](../../roadmap/rebaseline-2026-12.md): decisions 1, 3, 5, 6 and 7.
* [Sprint 07](../../roadmap/phase-2/sprint-07/sprint-spec.md), Objective 1.

## Context

Silver was built for Zurich. `subset.py` applied a bounding box to the national feed, `stops` carried
`geographic_scope` and `network_relation`, suitability counted hubs inside the region, and the box was part
of the configuration hash. A new city meant a new pipeline run, and the national `stop_times` (about 50 M
rows) was combined in memory.

Derived keys hashed a kind and a natural key. A second feed could produce the same natural key, and
adding a namespace later would re-key every Silver table and the identity map.

## Decision

### 1. Silver has no region

* No subset, no `ZurichConfig` in the pipeline, no boundary in the configuration hash or `contract.json`.
* `stops` is every Bronze stop. `geographic_scope` and `network_relation` are gone, as are `internal_*`,
  `crossing_*`, `mixed_routes` and `trip_ids`.
* `trips`, `routes`, `stations`, `calendar`, `calendar_dates`, `agencies`, `frequencies`,
  `service_days` and `identity_map` cover the whole feed.
* A city is a view over national Silver, applied at request time (Sprint 07, Objective 4). Until it
  exists, `region.py` holds the Zurich box for the web export and the delay sweeps, which apply it on read.
* Graph nodes are the stations at least one trip calls at. The `external` cut of ADR 0015 no longer
  exists: every hop between two stations is an edge.

### 2. The source is part of identity and of every path

`source_id` names a publisher, not a country. The Swiss feed is `ch-opentransportdata`
(`GTFS_S_SOURCE_ID` overrides it).

* `stable_key(source_id, kind, *parts)` hashes the source first. Every derived key changes once, with this
  contract version.
* Paths: `data/bronze/<source_id>/static`, `data/silver/<source_id>/{static,graph,diagnostics,compare,cascade}`.
  The Rust downloader writes to the same Bronze path.

### 3. `stop_times` is stored in trip buckets

`stop_times/bucket=NN.parquet`, 32 files, typed and marked with `*_state`. A trip's rows are in one file, so
pairing consecutive stops is exact within one. Writers choose the bucket with Polars' `hash` of `trip_id`,
which is not stable across Polars versions, so readers read the files and never recompute a bucket.
`contract.json` records the bucket count and the Polars version that wrote them.

### 4. Acceptance and suitability are national

The ADR 0016 reject limits and invariants run over the whole feed as before. Suitability facts are measured
over the whole network, one bucket at a time. Hubs are the 50 busiest stations in the country. Per-city
suitability returns with the city view.

## Consequences

* A new city needs no pipeline run.
* A national run holds one bucket of `stop_times` at a time. The measured peak is recorded in the closure
  report of the sprint.
* Contract 3 Silver is not readable by contract 4 code and is kept only until the Zurich parity check.
* The web export, the delay sweeps and the timetable comparer still describe Zurich through `region.py`;
  they are rebuilt on the city view in Objectives 4 and 5. The comparer reads the whole `stop_times`
  and is only fit for a small feed until then.
* Existing keys, aliases in `identity_aliases.csv` aside, are not comparable with contract 3 keys.
