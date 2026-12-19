# Sprint 07 Closure Report

## Sprint Information

**Sprint:** Sprint 07
**Planned Period:** 14/12/2026 – 03/01/2027
**Actual Period:** 15/12/2026 – 19/12/2026
**Theme:** One national network, Zürich as its first view
**Branches:** one per objective, Objective 5 on `feat/api-web-contract-4` (this PR)

---

## Sprint Goal (as specified)

Replace the Zürich subset with a national, region-free Silver layer, and get today's Zürich back as a view of it, so that the site does what it does at `v1.0.0` but reads a national model through a city view.

**All five objectives were delivered, and a sixth added during the sprint.** The site runs locally on contract 4 with seven cities and a city selector, which the spec had put in Sprint 08.

---

## Objectives Review

### Objective 1 – Contract 4 Foundations

**Status:** Done (PR #48). [ADR 0021](../../../architecture/adr/0021-region-free-national-silver.md): region-free Silver, a `source_id` namespace, `stop_times` partitioned by trip bucket in 32 files. `subset.py` is retired.

### Objective 2 – Journey Patterns

**Status:** Done (PR #50). [ADR 0022](../../../architecture/adr/0022-journey-patterns.md). 3,051,851 trips fall into 103,630 platform patterns and 40,346 station patterns. Every trip's stops and times rebuild exactly from patterns and `trip_times`: 49,754,822 events, none different. See [journey-patterns.md](../../../research/journey-patterns.md).

### Objective 3 – National Network

**Status:** Done (PR #51). 35,699 stations, 90,915 edges, 2,214,589 edge weights and 7,860 transfer edges, built in 3 min 33 s with a peak of 2.71 GB under the 3 GB cap. See [national-network.md](../../../research/national-network.md).

### Objective 4 – City List and City View

**Status:** Done (PR #52), beyond the spec. [ADR 0023](../../../architecture/adr/0023-city-list-and-city-view.md). The spec allowed bounding boxes only; the boundaries are swisstopo municipality polygons, with `zurich-v1` keeping the `v1.0.0` box for the parity check. A view takes under 4 s and 1 GB.

### Objective 5 – API and Web on Contract 4, Zürich Parity

**Status:** Done (this PR).

* **Export:** `export_web` takes cities, writes a folder for each and a `cities.json`. `--map-only` writes the map alone.
* **API:** `/api/compare` and `/api/vehicles` take a city and read through patterns, never the national `stop_times` (a Zürich day: 1.2 s, 770 MB). New: `/api/cities`, `/api/cities/<id>/files/<name>`, `/api/network` (the trips on each link on one date). [ADR 0019](../../../architecture/adr/0019-comparison-api.md) amended.
* **Web:** a city selector in the header, read live from the API; the Network page has a date picker. Time bands are gone from the Network and Analysis pages.
* **Parity:** [zurich-parity.md](../../../research/zurich-parity.md). The `zurich-v1` view matches `v1.0.0` on stations (1,580), edges (4,808) and trips per day. Two differences, both explained: the edge weights of 846 edges between two stations outside the box were understated in `v1.0.0` (a calendar built from the subset's trips only), and four stations on the edge of the box change from inside to boundary (843 inside against 847). The API's day of trips matches except 28 trips that only call at those four stations.

### Objective 6 – Direction on the Map (added)

**Status:** Done, not in the original spec. [network-direction.md](../../../design/network-direction.md). Links that run one way, or more than 1.25 times busier one way, carry an arrow from zoom 11.

---

## What Shipped Beyond the Objectives

* **Seven cities**: Zürich, Basel, Bern, Lausanne, Genève, Interlaken and the whole of Switzerland, which has its map only: the single-point-of-failure search is quadratic in the stations and would take hours on 26,000.
* **A live site**: every page reads its data from the API, for any date the timetable covers. The published, static site is unchanged and is a later decision.
* **Pipeline tests on a small feed**: the suite went from 285 s to 65 s, with one test keeping the national-sized feed.
* **The delay sweeps and `load_calls`** read `stop_times` a bucket at a time; the national read was killed at 3 GB.

---

## Deviations from the Spec

| Spec | What happened |
| --- | --- |
| Bounding boxes only | Municipality polygons and a simplified country polygon (about 500 m at the border, which can put a border station on the wrong side) |
| City selector, other cities and a national map are out of scope | Delivered, at the user's request |
| Contract 3 weights taken as the reference | They were wrong on 860 edges; the parity report says where |

---

## Not Done, and Carried Forward

* **The published site.** Its data for seven cities and seven dates would be about 140 MB (five cities measured at 103 MB), over the 70 MB limit of [ADR 0020](../../../architecture/adr/0020-static-published-dataset.md). The three comparisons between older publications were dropped from `published.config.json`, as only the 10/12 snapshot is on contract 4 in Silver.
* **Contract 3 Silver** (`data/silver/static` and `graph`, 306 MB) was deleted on 19/12/2026, after the parity check. The older top-level `cascade`, `compare` and `diagnostics` folders are from before the source namespace and were left.
* **Older publications on contract 4.** The eight earlier snapshots still need reprocessing (about 350 MB of Silver each).
* **The country's analysis and delays**, and a delay sweep for the country, are Sprint 08.
* **Not fully seen in a browser:** the arrows and city switching on the Delays page were built and tested but not looked at by the author.

---

## Verification

* `make ci` passes for the ingestion domain (Rust checks and tests, and 227 transform tests), the API (48 tests) and the web (133 tests, build), run on 19/12/2026.
* Parity check: `tools/parity_zurich_v1.py`, run on the 10/12/2026 snapshot.
