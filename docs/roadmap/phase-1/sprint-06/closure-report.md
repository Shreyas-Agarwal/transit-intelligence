# Sprint 06 Closure Report

## Sprint Information

**Sprint:** Sprint 06
**Planned Period:** December 21, 2026 – January 10, 2027
**Actual Period:** December 13, 2026 (closed ahead of the planned window)
**Theme:** From network model to a live, visible network
**Branches:** `feat/edge-geometry` (PR #30), `feat/map-frontend` (PR #31),
`feat/timetable-comparer` (PR #32), `feat/scheduled-animation`

---

## Sprint Goal (as specified)

Turn the Silver network into something you can see and watch, and join live data onto it.

**Met in part.** The network can be seen, compared across dates and watched running to its
timetable. No live data was ingested or joined, so scheduled and actual positions are not yet side
by side.

---

## Deviations from the specification

| Deviation | Detail |
| --- | --- |
| **Added: timetable comparer** | Not in the specification. It was chosen on December 13 as the next work, ahead of the animation: two dates, and the lines added, removed, rerouted or retimed between them. |
| **Added: a backend** | The comparer needed one. A FastAPI service in `domains/api` ([ADR 0019](../../../architecture/adr/0019-comparison-api.md)), which the animation then used too. |
| **Not done: real-time (Objective 4)** | Not started. The `realtime` crate still has no tests and has never been run against the live feed. |
| **Changed: vehicle positions** | Worked out in the browser from a day's trips, not precomputed. |
| **Changed: animated area** | Trips that touch the zone are shown along their whole route, not cut at the zone's edge. |

---

## Objectives Review

### Objective 1 – Edge Geometry

**Status:** Done (PR #30, [ADR 0017](../../../architecture/adr/0017-edge-geometry.md)). All 4,808
edges of the December 10 snapshot have a straight line. Following roads and rails is deferred.

### Objective 2 – Map Frontend

**Status:** Done (PR #31, [ADR 0018](../../../architecture/adr/0018-web-application-and-map-context.md)).
A home page and the network map with mode, time band and weekday filters, a colour-by-mode view,
light and dark themes, and water and borders from OpenStreetMap.

### Objective 3 – Scheduled-Vehicle Animation

**Status:** Done. A Run view with play, five speeds, a time slider, any date, and filters by mode
or line. It includes the previous day's trips that run past midnight. A full day is about 21,500
trips.

### Objective 4 – Real-Time Ingestion

**Status:** Not started.

### Added – Timetable Comparer

**Status:** Done (PR #32). Trips are compared by their stations and times, because `trip_id` does
not survive between publications. A line's route is what at least a tenth of its trips use. All
nine downloaded publications were transformed, so any two can be compared.

---

## Success Criteria

| Criterion | Result |
| --- | --- |
| Each PR passes `make ci` with updated docs and accepted ADRs | Met. ADR 0019 was accepted after PR #32 had merged. |
| The map renders the weighted network and filters correctly | Met |
| Animated positions agree with the timetable at sampled instants | Met. Unit tests cover it; a one-off run over a real day found every scheduled arrival at its station. |
| Live data is joined with a recorded match rate | **Not met** |

---

## Verification

`make ci` passes in `domains/ingestion`, `domains/api` and `domains/web`. The comparer and the
animation were run on the real feed and looked at in headless Firefox.

---

## Sprint Outcome

Three of four objectives delivered, plus a comparer that was not planned. The specification's cut
line expected real-time to slip, and it did.

Carried forward:

* Real-time ingestion and the join, starting with tests and a live check of the `realtime` crate.
* The `feat/ingestion-v3` storage decision, needed before live data is kept.
* The Zurich boundary, still a box by default.
* Where the site and the API are hosted.
