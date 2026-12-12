# Sprint 06 Specification

## Sprint Information

* **Period:** December 21, 2026 – January 10, 2027 (three weeks — deliberately longer than earlier sprints; see Scope and Risk)
* **Theme:** From network model to a live, visible network
* **Branch:** one branch and one PR per stage (`feat/edge-geometry`, `feat/map-frontend`, `feat/scheduled-animation`, `feat/realtime-join`)
* **Prerequisite:** Sprint 05 merged; ADR 0015 accepted or amended; the decisions below made.

---

## Re-scoping (2026-12-13)

A timetable comparer, not in this specification, was added on the network page
([ADR 0019](../../../architecture/adr/0019-comparison-api.md)). Objectives 1 to 3 were delivered;
vehicle positions are worked out in the browser rather than precomputed. Objective 4, real-time,
was not started. The sprint is closed: see the [closure report](closure-report.md) and
[retrospective](sprint-retrospective.md).

---

## Sprint Goal

Turn the Silver network into something you can see and watch, and join live data onto it:

```text
Network (Sprint 05)
    ↓
Edge geometry
    ↓
Weighted map
    ↓
Scheduled-vehicle animation
    ↓
Real-time ingestion joined to the network
```

The sprint's purpose is the project's actual goal — scheduled versus actual positions side by side. Everything before the last objective exists to support it.

---

## Background

Sprint 05 left a typed, tolerant Silver layer and a weighted station network (ADR 0015) that the real-time stage can join onto by the untouched GTFS ids. What is missing: nothing can yet be drawn (the feed has no `shapes.txt`), there is no front end, nothing animates the timetable, and the real-time ingestion code has never been tested or verified against the live feed.

---

## Decisions Required Before Starting

| Decision | Recommendation |
| --- | --- |
| Geographic boundary for "Zurich" (box, city polygon, canton) | Decide; a polygon needs a boundary dataset |
| Geometry: straight lines first, or OpenStreetMap map-matching | **Decided:** straight lines; map-matching deferred ([ADR 0017](../../../architecture/adr/0017-edge-geometry.md)) |
| Basemap and library | **Decided:** MapLibre GL, no tile basemap |
| Front-end framework | **Decided:** SvelteKit ([ADR 0013](../../../architecture/adr/0013-adopt-polyglot-domain-driven-monorepo-architecture.md#amendments)) |
| `feat/ingestion-v3` (lakehouse): park or adopt | Decide before Objective 4; conflicts with ADR 0014 |

---

## Objectives

Each objective ships as its own PR.

### Objective 1 – Edge Geometry

Every edge can be drawn. v1 is straight station-to-station lines (no new data); map-matched geometry is a later, separately decided step. **Deliverable:** a regenerable geometry artifact exportable for the browser.

### Objective 2 – Map Frontend

The weighted network on a map: edges by weight (width and colour), stations as nodes, filters for mode, time band and weekday, reading exported Silver output with no backend (ADR 0012). **Deliverable:** an ADR for the basemap/library and dependencies, then the front end, with its gates wired into `make ci`. Check git history for the removed Sprint 03 Network Explorer first.

### Objective 3 – Scheduled-Vehicle Animation

A clock and time slider with scheduled vehicles moving along the network on a chosen date, zone only, one service day at a time, handling trips past 24:00. **Deliverable:** precomputed vehicle positions and the animated view.

### Objective 4 – Real-Time Ingestion

The goal. In order: tests and live verification of the existing `realtime` crate; an ADR on real-time storage (lakehouse versus ADR 0014's local-first); the join of trip updates and vehicle positions onto the static network via the natural ids and the correct static snapshot; scheduled versus actual side by side. **Deliverable:** continuously ingested, verifiably joined live data with a measured match rate, plus tests and an ADR.

---

## Scope and Risk

Four stages in one sprint is more than any previous sprint has carried, and Sprint 04 is the cautionary tale. The proposed cut line:

* **Committed:** Objectives 1 and 2 (geometry, map) — the visible result.
* **Stretch:** Objective 3 (animation).
* **Likely Sprint 07:** Objective 4 (real-time), whose first step — verifying code that has never been tested against the live feed — is open-ended.

If Objective 4 slips, that is a re-scoping to record in this spec the moment it happens, not a carryover notice written afterwards. The order is fixed by dependency; it should not be reshuffled to make the dates fit.

---

## Out of Scope

OpenStreetMap map-matched geometry (unless decided in), the service-alerts feed beyond deciding its fate, deriving resilience or failure-propagation analytics, nationwide (non-zone) animation.

---

## Success Criteria

* Each objective's PR passes `make ci` with updated docs and (where required) an accepted ADR.
* The map renders the weighted network and filters correctly from exported Silver data.
* Animated positions agree with the timetable at sampled instants.
* Live data is joined onto the network with a recorded match rate, and the real-time path has tests.
