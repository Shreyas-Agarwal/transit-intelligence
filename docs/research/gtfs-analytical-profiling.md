# GTFS Analytical Profiling — Zürich zone

Sprint 05, Objective 1. Profiled from `data/silver/static/gtfs_fp2026_20261210` (the
2026-12-10 nationwide feed, zone = the region boundary of ADR 0015: lat 47.32–47.46,
lon 8.44–8.63, plus every trip that touches it). Reproduce with the queries in
`domains/ingestion/transform` against that Silver snapshot.

**Scale.** 107,858 stops (35,698 stations + 72,160 platforms) nationwide; in the zone
276,434 trips on 555 routes, 4.27 M stop times, 16,654 services, 21 agencies.

## Agencies

* 21 agencies serve the zone; none is unreferenced.
* **Name variants (1 pair):** *Aargau Verkehr AG* appears under two `agency_id`s (41, 899).
  Same operator, two ids — a grouping opportunity, not an error.
* **Replacement / information services:** *Verkehrsbetriebe Zürich* (849) and
  *Verkehrsbetriebe Zürich INFO+* (3849) are distinct agencies; INFO+ is a service
  variant of the same operator.
* **Proposed normalisation:** a derived `operator` grouping (name-normalised) layered over
  `agency_id`, never replacing it. **Deferred:** the mapping table itself.

## Routes

* **Mode mix (555 routes):** bus 298 (54%), rail 207 (37%), tram 39 (7%), funicular 6, ferry 5.
* **The feed uses extended route types** (700 bus ×267, 109 S-Bahn ×71, 102 ×43, 900 tram ×39,
  103 ×34, 117 ×19, 1400 funicular ×6, 1000 water ×5, …) — not the basic 0–7. Anything that
  assumes basic types silently misclassifies almost everything. → `modes.py` maps both.
* **`route_long_name` is 100% null.** Only `route_short_name` ("S10", "11") is present, with
  `route_desc` as a coarse class code (B 251, S 51, T 39, IR 34, …). The public line identity
  is therefore agency + short name + type.
* **`route_id` embeds the timetable year** (`91-10-A-j26-1` → `…-j27-1`). 192 of 298 distinct
  lines have more than one `route_id` (year and direction variants). → ADR 0015's `line_key`.

## Stops

* **Station vs platform is modelled explicitly and consistently.** 35,698 `location_type = 1`
  stations ("Parent…" ids) and 72,160 platform stops, every platform pointing at a parent that
  exists. `didok` is populated on **all** 107,858 stops.
* **Platforms per station:** median 2, p99 6, max 43; 13,838 stations have a single platform.
* **Duplicate names:** only 9 names are shared by more than one station (18 stations) — e.g.
  *Basel Bad Bf*, *Thoiry, mairie* — so name is not a key but collisions are rare.
* **Coordinates:** no null-island (0,0) points. 6,101 stops lie outside Switzerland (foreign
  stops on cross-border services) — expected, and classified `external` by the boundary.
  Platforms sit a median 6 m from their station (p99 137 m); **14 are over 500 m away**
  (max 3.05 km) — candidates for review, deferred.
* **Zone classification:** 3,635 internal, 1,953 boundary, 102,270 external stops.
* **Name prefix is not a boundary:** `"Zürich…"` includes the airport (Kloten) but a simple
  city box excludes it and admits ~1,000 neighbouring stops → ADR 0015 open decision.

## Trips

* **Utilisation is heavily skewed:** median 148 trips per route, max 5,979.
* **Stops per trip:** median 14, min 2, max 40; no single-stop trips.
* **Duration:** median 0.4 h; max 18.2 h; 12 trips exceed 12 h (long-distance/night services).
* **20,309 trips run past midnight** (a time ≥ 24:00:00) — times must be seconds since the
  service day start, never clock times.
* **Services are mostly single-trip:** 16,654 services, median 1 trip each — service ids
  describe a trip's operating days, not a timetable pattern, so frequency needs the calendar.
* No trip lacks a headsign or direction; no stop has arrival after departure; 8,612 stop
  times (0.2%) have non-default pickup/drop-off rules.
* **`frequencies.txt` contributes nothing to the zone** (0 rows): the feed is fully expanded
  trips, so headway is derived from scheduled departures, not declared.

## Findings that shaped the design

1. Typed columns are mandatory (times > 24h, extended route types).
2. The station is the right node: `didok` makes platform → station roll-up exact.
3. `route_id` and platform ids are not stable across feeds; `line_key` and station ids are.
4. The boundary is a modelling decision, not a data fact.

## Deferred

Operator grouping table; the 14 far-platform review; per-agency naming reconciliation.
