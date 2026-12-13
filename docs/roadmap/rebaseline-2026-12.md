# Roadmap Rebaseline: December 2026

* **Date:** 13/12/2026
* **Status:** Planning. The phase order below replaces the one the roadmap held until Phase 1 closed; the [roadmap README](!readme.md) is updated to match.
* **Not an ADR.** This records a change of direction and the trade-offs behind it. Each technical decision listed here gets its own ADR when it is implemented.

---

## Why the plan changes

Phase 1 closed on 13/12/2026 with a typed Silver layer, a weighted station network, a map, a scheduled-vehicle animation and a timetable comparer, all for Zurich. Real-time ingestion, the last Phase 1 objective, was not started.

Real time is still the platform's main goal. What changes is the order: before adding live data, find out whether the code generalises beyond one city. Real time is moved back because:

* **It adds standing infrastructure.** A poller running all the time, the Redpanda ledger, and services that must stay up. Deploying that before the rest of the system is mature would make every deployment harder.
* **The next analytical step does not need it.** Delay cascades can be studied first on the scheduled ("happy path") timetable, at platform level, because the feed carries platform ids. That needs the whole network, not live data.
* **Moving fast on breadth is the deliberate choice.** A national network that works but is not yet perfect is worth more now than a real-time Zurich.

Expansion comes first: Switzerland, then other countries. Real time returns once the system is mature.

### What each path tests

Both paths need the same data engineering and the same network science: a typed, validated model of stations, connections and timetables. They differ elsewhere:

| | Many cities, static GTFS | One city, GTFS-RT |
| --- | --- | --- |
| What it proves | The data model takes feeds from different publishers and countries; the architecture is reused without city forks | Observed operations next to planned ones; the network's behaviour as it happens |
| Time | The schedule only | The schedule and what actually ran |
| Network science | Static and scheduled structure, compared across networks | The same, plus dynamic propagation |
| Systems work | Batch jobs over files | Continuous polling, an event ledger, a join service |
| Running and deploying | Little infrastructure; easy to deploy | Standing services; harder to deploy |

Taking the static path first is a bet that real time is better built on a model already proven on many networks than on one shaped around Zurich. The cost is accepted: until real time arrives, the platform shows what is planned, not what happened.

---

**Since this was written:** a first version of the scheduled-path cascades, and a static analysis of
the network's weak points, were [delivered on Zurich](network-analysis-and-delays.md) before Sprint 07.

---

## Phase order: before and after

| Before | After |
| --- | --- |
| Phase 1: Zurich operational observatory (incl. real time) | **Phase 1: Zurich**, closed 13/12/2026 without real time |
| Phase 1.5: Zurich canton and ferries | Absorbed into Phase 2: ferries and the canton are part of the national feed |
| Phase 2: Switzerland | **Phase 2: Switzerland**, next, with cities selectable as views |
| Phase 2.5: Passenger pressure | Not placed |
| Phase 3: External perturbation | Not placed |
| Phase 4: Cross-city validation (New York, London, Tokyo) | Split into **Phases 3 to 6** below |
| Phase 5: Research and simulation | Not placed; scheduled-path cascades are the first step towards it |
| — | **Phase 3: European foundation** (Zurich, Stockholm, Amsterdam, Brussels, Oslo) |
| — | **Phase 4: Historical network intelligence** (Copenhagen, Paris/Île-de-France, New York) |
| — | **Phase 5: Indian expansion** (Delhi NCR, Chennai, Bengaluru, Mumbai, Kolkata; candidates) |
| — | **Phase 6: Global stress tests and interoperability** (London, Tokyo) |
| Real time inside Phase 1 | Not placed; returns once the system is mature |

---

## Measured baseline

From the 13/12/2026 national feed, read-only, under the 3 GB cap:

| Measure | Value |
| --- | ---: |
| `stop_times` rows | 49,754,822 |
| Trips | 3,051,851 |
| Distinct stop patterns (ordered stop list of a trip) | 103,630 |
| Stops (platforms and stations) | 107,858 |
| Top-level stops (no parent station) | 35,699 |
| Trips with a `block_id` | 564,422 (18%) |
| Time to derive every pattern, 16 trip buckets | 6 s |

ADR 0011 gives 1.58 M trips; the December feed spans two timetable years, so counts from earlier snapshots understate it.

**What this shows.** Batch processing of the national feed already fits in 3 GB: validation and edge construction scan all 50 M rows today. What does not fit is holding things in memory: `subset.py` combines `stop_times` in memory, the API builds a Python object per trip of a day, the browser cannot animate the whole country, and betweenness is exact only up to 2,000 stations.

---

## Decisions in this rebaseline

These are agreed in planning. They are not yet ADRs.

1. **Silver is national and region-free; a city is a view.** No region in Silver tables, configuration hash or suitability. A city is a boundary applied at request time over national Silver, giving its nodes, boundary edges, trips, hubs and suitability, cached per region and snapshot. A new city never needs a new pipeline run.
2. **Journey patterns become canonical Silver.** A pattern is the ordered list of platforms a trip calls at; a trip refers to a pattern and carries its times. `stop_times` is kept as the event table, so the future real-time join on `trip_id` and `stop_sequence` and invariant G5 (no invented adjacency) are unchanged. Patterns make a city's trips a small lookup, give the simulation a path through platforms, and give Phase 4 a unit of change.
3. **`stop_times` is stored partitioned by trip bucket.** The bucket trick in `graph.py` becomes the storage layout, so each stage reads one partition at a time rather than re-scanning the whole table.
4. **Cities come from a list under version control.** Each entry has an id, a name, a country and a boundary: an OpenStreetMap or swisstopo polygon, or a bounding box, with the boundary's source recorded. User-drawn areas are not offered yet, because they defeat caching.
5. **`source_id` is part of identity now.** Derived keys hash a source namespace as well as the kind and natural key, and Bronze and Silver paths carry it. Switzerland has one feed, but adding it later would mean re-keying and migrating `identity_aliases` and `identity_map`.
6. **The pipeline stays on Polars.** DuckDB is reconsidered only if a single API query needs more than about 1 GB. The browser keeps DuckDB-WASM (ADR 0012).
7. **3 GB stays a design budget,** not only a limit of the development machine. Paris and New York are of the same order of size; a pipeline that streams within a fixed budget takes them without a rewrite.

### ADRs these will affect

| ADR | What changes |
| --- | --- |
| [0011](../architecture/adr/0011-gtfs-static-preprocessing-and-zurich-subset-strategy.md) Zurich subset | Replaced: no subset in the pipeline |
| [0015](../architecture/adr/0015-transit-network-representation-and-silver-data-contract.md) Silver contract | Node definition and boundary (sections 1 and 5) move to the region view; open decision 1 (the boundary) is settled by decision 4 |
| [0016](../architecture/adr/0016-silver-reliability-model.md) Reliability model | `geographic_scope` and `network_relation` leave Silver; suitability splits into national acceptance and per-region suitability; key encoding gains `source_id` |
| [0019](../architecture/adr/0019-comparison-api.md) Comparison API | Compares two national snapshots through a city view |
| [0018](../architecture/adr/0018-web-application-and-map-context.md) Web application | City selector; national view shows the graph without animation |

The Silver contract moves to version 4.

---

## Effect on the current system

| Component | Today | After Phase 2 |
| --- | --- | --- |
| Region | Bounding box in `ZurichConfig`, applied in the pipeline | City list, applied as a view |
| Silver tables | Zurich subset, about 35 MB per snapshot | National, `stop_times` partitioned, plus patterns |
| Graph | Zurich station graph | National station graph; a city's graph is a view of it |
| Analytics | Exact betweenness under 2,000 stations | National: sampled; per city: exact, cached |
| Suitability | Per Zurich | Acceptance national; suitability per city view |
| Identity | Keys without namespace; snapshot ids such as `gtfs_fp2026_20261210` | `source_id` in keys and paths |
| API | A day of Zurich trips as Python objects | A day of a city's trips via patterns |
| Web | Zurich only | City selector; national graph view |
| Comparer | Two Zurich subsets | Two national snapshots, viewed per city |

---

## Phase 2: Switzerland

### Objective

Run the whole Swiss network through the pipeline and let the user choose a city, derived from the national network on request.

### Work, in dependency order

1. **Contract version 4 foundations.** `source_id` in keys and paths; region removed from Silver; partitioned national `stop_times` written by streaming.
2. **Journey patterns.** Patterns, pattern stops, trips referring to patterns; tests that every trip's stop order is reproduced exactly.
3. **National network.** National stations, edges and edge weights; national analytics (components, sampled betweenness); acceptance checks over the whole feed.
4. **City list and view.** The list under version control, Swiss cities first; the view that derives nodes, boundary edges, trips, hubs and suitability; caching per city and snapshot.
5. **API and web.** City selector, per-city animation and comparison, national graph view.
6. **National questions.** Operators, agencies and networks; mode consistency; how Zurich connects to the rest of the country.

### Exit criteria

The phase brief's questions, each answered in the system:

| Question | Answered by |
| --- | --- |
| Can the canonical model take the national dataset? | National Silver under contract 4, accepted within 3 GB |
| Can operators be told apart from agencies and networks? | `agency` from the feed; tariff networks such as ZVV and operator groupings from a hand-maintained mapping under version control, never inferred, because GTFS has no network concept |
| Can intercity and regional connections be represented? | National edges by mode, with trip counts per time band |
| Are transport modes handled consistently? | One mode mapping across rail, tram, bus, boat and mountain railways, with counts per mode reported |
| Is the national graph free of duplicate stations and connections? | Station identity from `didok` (ADR 0015); one edge per station pair and mode; checks that fail on duplicates |
| Does the pipeline handle the volume? | Full national run under the 3 GB cap, verified |
| Are national analytics meaningful? | National metrics published with their sampling stated |

**How Zurich connects to Switzerland.** In a national graph Zurich is trivially connected, so the question is asked as: which stations are the gateways, how many trips per day cross the city boundary by mode, and which smallest set of stations would separate Zurich from the rest. The last is the first hook for the cascade simulation.

### Known limits

* **Vehicle blocks cover 18% of trips.** Cascades through vehicle circulation can only be modelled where blocks exist; platform conflicts and missed transfers can be modelled everywhere.
* **Tariff networks are not in the feed.** The mapping is manual and starts small.
* **National betweenness is sampled.** Exact values are computed per city only.

---

## Phases 3 to 6

Their scope is set out in the [roadmap README](!readme.md). Phase 2 builds only the parts that are expensive to add later: the source namespace, the region as a view, streaming storage within the memory budget, provenance per feed, and one point where a format adapter feeds Silver. NeTEx, GTFS-JP, operator APIs and data-quality classes are built when a phase needs them, not in Phase 2. The timetable comparer (ADR 0019) is the starting point for Phase 4.

---

## Not placed

These stay on the roadmap without a phase:

* **Real-time observability:** GTFS-RT ingestion, the Redpanda ledger, snapshot-diff state, replay and live delay propagation (Phase 1 objective 4 and the Phase 1 deliverables it carried). The `feat/ingestion-v3` question moves with it.
* **Passenger pressure and demand dynamics.**
* **External perturbation systems:** airports, weather, events.
* **Research and simulation** beyond scheduled-path cascades.

---

## Open questions

1. Where real time, passenger pressure, perturbation and simulation fit once Phase 2 is done.
2. Hosting, still undecided from Phase 1.
3. Sprint breakdown for Phase 2 after [Sprint 07](phase-2/sprint-07/sprint-spec.md).
4. Which Swiss cities start the list.
