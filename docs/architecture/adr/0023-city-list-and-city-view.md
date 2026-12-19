# ADR 0023: City List and City View

## Status

Accepted. Builds on [ADR 0021](0021-region-free-national-silver.md); amends
[ADR 0016](0016-silver-reliability-model.md) section 7.

## Date

15/12/2026

## Related

* [Sprint 07](../../roadmap/phase-2/sprint-07/sprint-spec.md), Objective 4.
* [ADR 0022](0022-journey-patterns.md): the patterns the view reads.
* [The national network](../../research/national-network.md).

## Context

Silver is national and has no region. The site shows one city, Zürich, and Sprint 08 adds more.
Something has to say what a city is and cut it out of the national network, so that the export, the
API and the timetable comparer read the same thing.

## Decision

### 1. A list of cities, in version control

`domains/ingestion/transform/cities.toml`, read with `tomllib`: `id`, `name`, `country`, `source`
and a `boundary`, which is one of:

| Type | Meaning |
| --- | --- |
| `bbox` | A latitude/longitude box (WGS84) |
| `geojson` | The area of a GeoJSON Feature under `boundaries/`: a municipality polygon from swisstopo's swissBOUNDARIES3D |
| `union` | Inside any of its parts |

Any other type is refused with its name. A city's `source` must be the source the run reads.

A city is a municipality, because that is what "the city" means to a reader; a box takes in
the neighbouring towns. Of the 843 stations inside the box that Zürich used at `v1.0.0`, 367 have no
"Zürich" in their name (Kloten, Dübendorf, Zollikon). A name is no better as a test: it misses
those and matches `Hinwil, Zürichstrasse`.

| City | Boundary |
| --- | --- |
| `zurich` | The municipality of Zürich, plus a box around the airport, which lies in Kloten |
| `zurich-v1` | The box of `v1.0.0`, kept so the view can be compared with that release |
| `bern`, `lausanne`, `geneve`, `interlaken` | The municipality |

**New data input.** swisstopo's swissBOUNDARIES3D is open use with the source named. The polygons are
fetched once with `tools/fetch_boundaries.py` (standard library only) and committed under
`boundaries/`, so a run never needs the network and a boundary change is a reviewed diff. A point
is tested with a ray cast, with no geometry library. The airport box is a stand-in until the ZVV
airport fare zone, which the canton publishes, replaces it.

### 2. A city is a view over a snapshot, not a copy

`city_view.build_city_view(city, version)` derives, from national Silver and the national graph:

| Part | Rule |
| --- | --- |
| Regional trip | A trip with a stop (platform) inside the boundary, broken trips included |
| Inside station | A station whose position is inside the boundary |
| Boundary station | Any other station a regional trip calls at |
| Edges, weights, transfers | The national ones between those stations, whichever trips make them |
| Trips per day | Trips of the patterns with an inside stop (`pattern_stops`), averaged per weekday through the service calendar |
| Hubs | The 50 busiest inside stations by trips per day |
| `node_metrics`, corridors | Computed on the view, with exact betweenness (to 6,000 stations) |

The edge rule is the one the contract 3 Zurich graph used: a hop was dropped only if it touched a
station no trip of the city calls at. On the 13/12/2026 feed it gives the same 1,580 stations and 4,808
edges, with the same trip counts.

### 3. Suitability is judged per city

[ADR 0016](0016-silver-reliability-model.md) section 7 spoke of "the region". It now means
the city's own trips and stations: the broken-trip share, the untimed and unresolved event shares,
and the hubs and bridges are measured over regional trips and inside stations. The national
`suitability.json` stays as it is, for the whole country.

### 4. Cached per city and snapshot

`data/silver/<source_id>/city/<city>/<version>/` holds the frames and `view.json` (the city, the
boundary, row counts, diagnostics and suitability). It is written to a staging directory and moved
into place, with a `latest` that only moves forward, like every Silver output. A cached view of
another contract version is ignored and rebuilt.

## Consequences

* Adding a city is a `cities.toml` entry. No Silver is rebuilt.
* Each city takes 2 to 3 s and 1.0 GB peak at most, so a city view does not need the national run's budget.
* Weights are national, so on a boundary hop they include trips that never enter the city.
* A municipality is the whole municipality: the parts of it with no stop are inside the boundary and
  cost nothing, and a stop just over the border is a boundary station, not an inside one.
* A cached view records its boundary (the polygon's hash included) and is rebuilt when it changes.
* The web export and the delay sweeps take a city, and `region.py` is gone. The sweeps read
  `stop_times` a bucket at a time and keep the day's trips that call inside the city.

## Alternatives considered

* **Edges only from regional trips' hops.** Cheaper to explain, but it drops hops the contract 3
  graph kept, and the Zurich parity check would then differ for no good reason.
* **Writing a city's tables into Silver.** A copy that goes stale when the boundary changes.
