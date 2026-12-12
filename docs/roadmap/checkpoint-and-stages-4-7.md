# Checkpoint (2026-12-13) and the plan for Stages 4–7

Read this first when resuming. It records where the project stands, what is decided and
what is not, and **what** each remaining stage must deliver. It deliberately says *what*,
not *how* — each stage starts by checking this against the code and writing its own ADR.

The end goal is **real-time ingestion joined onto the network, with scheduled and actual
vehicle positions shown side by side on a map.** Stages 4–6 are the foundation that goal
stands on; Stage 7 is the goal.

---

## 1. Where we are

**Update, Stage 5 (map frontend,
[ADR 0018](../architecture/adr/0018-web-application-and-map-context.md), Accepted):** done. The home page, the network
map with mode, time band and weekday filters, an optional colour-by-mode view and a light/dark
switch are built in `domains/web`. The map also draws water, the Zurich city
boundary and country borders from OpenStreetMap.

**Update, Stage 4 (edge geometry,
[ADR 0017](../architecture/adr/0017-edge-geometry.md), Accepted):** merged
(PR #30). All 4,808 edges of 2026-12-10 have a straight line; road- and
rail-following geometry (v2) is deferred.

**Update, Silver hardening (contract version 3,
[ADR 0016](../architecture/adr/0016-silver-reliability-model.md), Accepted):** merged ahead of
Stage 4. The bullets below describe the state at the end of Sprint 05.

### Done and verified on the real nationwide feed

* **Bronze:** Rust downloader (`domains/ingestion/extract/ckan`) → `data/bronze/static/<version>/`,
  raw strings. Nine snapshots present, `20260801` … `20261210`.
* **Silver (static) and the network:** `domains/ingestion/transform`, contract version 2
  ([ADR 0015](../architecture/adr/0015-transit-network-representation-and-silver-data-contract.md),
  Accepted). Typed columns, quarantine-based tolerance, stable derived keys,
  coordinate boundary, service calendar, station-level graph, per-weekday/time-band weights,
  walking transfers, baseline analytics, and a snapshot-to-snapshot comparison.
  Output: `data/silver/static/<version>/`, `data/silver/graph/<version>/`,
  `data/silver/compare/<old>__<new>/`.
* **Scale on 2026-12-10:** 1,580 stations, 4,808 edges, 132,955 weight rows; runs in ~67 s under
  a 3 GB memory cap. Everything is one connected network once walking transfers are included.
* Sprint 05's five objectives are complete (objective 3, the ADR, awaits acceptance) — see its
  [closure report](phase-1/sprint-05/closure-report.md) and
  [retrospective](phase-1/sprint-05/sprint-retrospective.md). Stages 4–7 are specified as
  [Sprint 06](phase-1/sprint-06/sprint-spec.md). The
  [profiling](../research/gtfs-analytical-profiling.md) and
  [semantic model](../design/transit-semantic-model.md) docs describe the data.

### Not started

The scheduled-vehicle animation (6) and everything real-time (7). The realtime crate `domains/ingestion/extract/realtime` exists (poller,
decoder, Redpanda producer) but has **no tests and has never been verified**; the
`service-alerts` crate is a stub.

### Decisions still open (need the human)

| Decision | Default in place | Notes |
| --- | --- | --- |
| **Geographic boundary** of "Zurich" | lat 47.32–47.46, lon 8.44–8.63 | A box cannot express the city limit and admits neighbouring municipalities; a polygon is a new data source. Part of ADR 0015. |
| **`feat/ingestion-v3`** (MinIO + Polaris + Iceberg) | parked | Changes how Bronze is stored; conflicts with ADR 0014's local-first design. Must be decided before Stage 7 storage. |
| **Operator grouping** (e.g. two *Aargau Verkehr AG* ids) | none | Deferred from profiling. |

---

## 2. Rules that apply to every stage

From `AGENTS.md`: one PR per stage, never commit to `main`; **no new libraries/frameworks
without the human's consent** (this includes front-end packages and map libraries); **an ADR before
any schema or data-flow change**; docs updated in the same PR; the Definition of Done is
`make -C domains/ingestion ci` (fmt, clippy, cargo test, ruff, pyright, pytest) with zero
issues — and Node gates wired in if a Node package is added; never weaken or delete tests.

Standing preferences: **no Claude attribution in commits or PR text**; keep logical,
reviewable commits (not one large commit); the Silver layer is the base of the whole system,
so favour a solid contract and tolerant ingestion over speed; keep the nationwide transform
inside a **3 GB** budget (verify under a hard cap, see §5).

---

## 3. The contract Stages 4–7 can rely on

* **Natural ids are never rewritten.** GTFS-RT refers to `trip_id`, `stop_id`, `route_id`;
  Silver keeps them verbatim. Derived keys (`stop_key`, `station_key`, `line_key`, `edge_key`)
  are stable 53-bit integers, safe in JavaScript.
* **Times are `Int32` seconds from the service-day start** (`arrival_secs`, `departure_secs`);
  values ≥ 86,400 are normal (a trip after midnight belongs to the *previous* service day).
* **Station = `coalesce(didok, parent_station, stop_id)`**, after aliases. The roll-up is exact.
* Stops and nodes carry `geographic_scope` and `network_relation`; `location_state` may be
  other than `ok`, so a map must handle a station without coordinates.
* Consumers check `suitability.json` for their use.
* `edge_geometry.parquet` has one line per edge, `[lon, lat]` from source to target; lines can be
  null for unlocated stations (ADR 0017).
* `service_days (service_id, date)` says which trips run on a date.
* Every output carries `contract.json` (version, boundary, row counts, diagnostics, warnings).
  Consumers must check `contract_version`.
* `edge_weights` is `(edge_key, ISO weekday, time band, trips_per_day, implied_average_headway_min)`; bands:
  `night` 0–6, `am_peak` 6–9, `midday` 9–16, `pm_peak` 16–19, `evening` 19–24 (source departure hour).

---

## 4. The stages

### Stage 4 — Edge geometry

**Done** (ADR 0017). v2 is deferred. For Stage 5: 40 edges are over 100 km (long-distance trains),
A → B and B → A lines coincide, and the browser export format is still to be chosen.

**Goal:** every edge in `edges.parquet` can be drawn on a map.

**Deliver**
* A geometry artifact for edges (and nodes already have lat/lon), exportable for the browser.
* v1 = straight station-to-station lines (no new data or dependency).
* A clear seam so v2 (road/rail-following geometry from OpenStreetMap) can replace v1 later
  without changing anything that consumes edges.

**Decide first:** whether v2 is in scope now or deferred (recommended: deferred). v2 needs its own
ADR and the human's consent (new data source, likely new tooling).

**Done when:** each edge has geometry; the artifact is regenerable from Silver; a test covers it;
docs updated. Known data note: ~14 platforms are >500 m from their parent station (profiling doc) —
check they don't distort lines.

### Stage 5 — Map frontend

**Goal:** see the weighted network on a map in the browser.

**Deliver**
* **Decided:** SvelteKit, MapLibre GL and DuckDB WASM ([ADR 0013](../architecture/adr/0013-adopt-polyglot-domain-driven-monorepo-architecture.md#amendments)); no tile basemap.
* An **ADR** for the map package and its exact dependency list, and for the water and boundary layer
  (data source and licence).
* A static-export step producing browser-ready artifacts from Silver (ADR 0012: browser-local
  analytics, Parquet via DuckDB WASM, **no backend in Phase 1**).
* Render edges with width/colour by weight and stations as nodes.
* Filters for **mode, time band and weekday** (all present in the data already).

**Before starting:** check git history for the Sprint 03 "Network Explorer" — it may have been
removed with the old TypeScript prototype and parts may be reusable.

**Done when:** the map shows the network, the three filters work, the data it reads is the
exported Silver output, and the front end's own lint/build/test gates run in `make ci`.

### Stage 6 — Scheduled-vehicle animation

**Goal:** watch the timetable run: vehicles moving along the network on a chosen date.

**Inputs already available:** typed stop times, `service_days`, Stage 4 geometry.

**Deliver**
* A way to compute where each scheduled vehicle is at a given moment on a given date
  (interpolating between consecutive stop times along the Stage 4 geometry).
* A clock/time-slider in the map; vehicles drawn and updated.
* Pre-computed output for **one service day at a time, zone only** — the full nationwide
  schedule is far too large to animate.

**Must handle:** trips with times ≥ 24:00 (belonging to the previous day's service), dwell
at stops, and trips that run only on the chosen date.

**Done when:** a chosen date plays smoothly for the zone, positions agree with the timetable at
sampled instants (a test), and the volume/performance limit is documented.

### Stage 7 — Real-time ingestion (the goal)

**Goal:** live delays and positions joined onto the network, shown beside the schedule.

**Deliver, in this order**
1. **Verify what exists.** Tests for the `realtime` crate (none today), then a verification of the
   poller against the **live** feed. Decide the fate of the `service-alerts` stub.
2. **Storage decision (ADR):** is the lakehouse (`feat/ingestion-v3`: MinIO, Polaris, Iceberg) the
   real-time storage plan, or does ADR 0014's local-first design stand? Needed before anything is persisted.
3. **The join:** attach live trip updates and vehicle positions to the static network using the
   untouched natural ids (`trip_id`, `stop_id`) and the stored keys, via the correct static
   snapshot for the feed's time.
4. **Side-by-side view:** scheduled position (Stage 6) vs actual position, and delay on edges/stations.

**Must handle (requirements the join has to meet):** a real-time trip that matches no static
trip (added/unscheduled), canceled and skipped stops, partial or missing fields, feeds arriving
late/duplicated/out of order, and which static version applies when the timetable changes.
Silver's tolerance principle applies: tolerate and *count* defects, never drop silently.

**Done when:** live data is ingested continuously and verifiably, joined with measured match
rate, and visible against the schedule; the realtime path has tests and an ADR.

---

## 5. Practical notes for the next session

* **Toolchain:** `eval "$(~/.local/bin/mise activate bash)"` first (puts `uv`, `cargo` on PATH).
* **Run the pipeline:** `cd domains/ingestion/transform && uv run python -m ingestion.transform latest`
  (or `--version <bronze snapshot>`); compare snapshots with
  `uv run python -m ingestion.transform.compare first last`. Download new data with
  `cargo run --release -p ckan` from `domains/ingestion/extract`.
* **Always cap memory when running or experimenting:**
  `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 <command>`. Without it an
  overrun gets the whole desktop (VS Code) killed — this has happened.
* **Pushing:** plain `git push` has no HTTPS credentials here; use
  `git -c credential.helper= -c credential.helper='!gh auth git-credential' push`.
  `gh pr edit` fails on a classic-projects error; use `gh api -X PATCH repos/…/pulls/N` instead.
* **Where things are:** Silver contract and casts `contract.py`; ids `ids.py`; stations
  `stations.py`; calendar `service_calendar.py`; boundary and subset `subset.py`; network
  `graph.py`; analytics `analytics.py`; validation `validate.py`; comparison `compare.py`.
  Real-feed test fixture: `tests/fixtures/real_excerpt/` (regenerate with `make_real_excerpt.py`).

### Known limitations to keep in mind

* The boundary box is a default, not a decision (above).
* `compare` matches trips by `trip_id`; a trip that starts/stops touching the zone shows as
  added/removed, and trip ids occasionally get reused for different trips.
* Betweenness is exact up to 2,000 stations and a deterministic pivot sample above.
* `frequencies.txt` is empty for the zone: headway is derived from scheduled departures.
* `data/silver/*/gtfs_fp2026_20260819` was produced by the old v1 contract — re-transform before using.
* Weights average over the whole feed validity window (~one year); a date-range option does not exist yet.
