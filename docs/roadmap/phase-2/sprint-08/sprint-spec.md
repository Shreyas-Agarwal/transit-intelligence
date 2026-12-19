# Sprint 08 Specification

## Sprint Information

* **Period:** 21/12/2026 – 10/01/2027 (three weeks, covering the holidays)
* **Phase:** 2, Switzerland
* **Theme:** How well is Switzerland connected, how evenly, and how fragile? Reachability, temporal connectivity, mode dependency and corridor closures
* **Branch:** one branch and one PR per objective
* **Prerequisite:** Sprint 07 closed; the decisions below made.

---

## Sprint Goal

Answer, for every station in the country and with a stated method, one question: **how many places can a person reach from here within 30, 60 and 90 minutes, and how does that change with the time of day and the day of the week?** The same runs give three views of it: how much a place can *reach* (origin accessibility), how many places can *reach it* (destination accessibility), and how connected the country is as a whole (the share of place pairs within reach). Then show how unevenly that access is spread over the land, how much of it each transport mode carries, and how much of it a closed corridor takes away.

```text
A snapshot that covers the current timetable year
    ↓
A routing engine (earliest arrival over journey patterns)
    ↓
Reachability R(v, t, τ) for every station, one baseline
    ↓
National heatmaps at 30, 60 and 90 minutes, and an inequality measure
    ↓
Temporal connectivity: time of day, day of week, evening, last departures
    ↓
Service frequency, underserved places
    ↓
Multimodal dependency: the network without a mode
    ↓
Vulnerability: corridor closures and scheduled what-ifs
    ↓
Efficiency of journeys, and transfer coordination
```

At the end of the sprint the site has an Access page: a map of the whole country coloured by reachability, a choice of 30, 60 or 90 minutes, a choice of time and day type, and a click on a station that shows the places it reaches, and an experiments view for closures and mode removal. A research note states what the numbers do and do not mean.

---

## Background

Sprint 07 gave the platform a national, region-free Silver layer: 35,699 stations, 90,915 edges, 7,860 walking transfers, 103,630 journey patterns, and `trip_times` for 3.05 M trips. Everything the site shows so far is a count of scheduled trips on links (the Network page) or a simulation of delays on them (Delays). Nothing yet asks what a *traveller* can do with the network: how far they get, how soon, and with how many changes.

That question needs a new kind of computation. The Network page counts trips per link. Reachability needs the earliest arrival at every other station from a given start and time, which means following connections in time. The graph artefacts do not carry that; the patterns, `trip_times`, `service_days` and `transfer_edges` do.

Two facts about the data matter before design:

* **The snapshot.** `gtfs_fp2026_20261210` has a calendar that ends on 17/12/2026, so it describes the timetable year that has just ended. The new year starts on 13/12/2026. A "typical weekday" computed on the old year would be a statement about a timetable nobody can ride. Objective 1 gets a snapshot for the new year.
* **Stations are not places.** A rail station, the tram stop outside it and the bus stops around it are separate stations unless the feed groups them (national-network.md). Counting stations as destinations would reward a city with many bus stops. The destination is a *place*: stations merged by name and proximity.

---

## Decisions Required Before Starting

| Decision | Recommendation |
| --- | --- |
| Where the routing engine runs | A Rust crate in the ingestion workspace, reading Silver parquet. It needs no new third-party crate (`parquet` and `clap` are in the workspace; threads from `std`). Pure Polars cannot do it: an all-origins search is millions of small dependent steps. The alternative, Python with `numpy`, is a new dependency and needs the operator's consent (AGENTS.md section 2). |
| Algorithm | RAPTOR over journey patterns, with a range query over the departure window. It works on patterns directly, which Sprint 07 built, and needs no time-expanded graph. |
| What is a destination | A *place*: stations merged when they share a normalised name within 500 m, or are joined by a feed transfer of under 200 m. Counts are in places. Stations stay the origins. |
| Three views of accessibility | **Origin:** R(v,t,τ), the places reachable from v. **Destination:** A(u,t,τ), the places from which u is reachable within τ. **Network-wide:** the share of ordered (origin station, destination place) pairs, the place not the origin's own, with a journey within τ, nationally and per canton. They are not symmetric: timetables are directional and time-dependent, so a train from A reaching B in 60 minutes says nothing about B reaching A. The three come from the same all-origins runs: each origin's result adds to a per-destination counter, so A costs a counter, not a second search. |
| When an origin counts towards A | An origin v counts for destination u at departure time t if it reaches u within τ for at least half of the window's departures (3 of 6), the same median rule as R. Origins count once each; they are places, not people. |
| What T includes | Waiting at the origin from the departure time, riding, waiting at changes, and walking on feed transfers. No walking from or to anywhere that is not a station (no first or last mile). |
| Departure time | A window, not an instant: six departures every 5 minutes from `t` to `t + 25`, reported as the **median** of R. One instant is lumpy: missing a bus by a minute changes R a lot. |
| Maximum changes | 5 (6 rounds). A search with more changes is not a journey anyone makes. |
| Day types | Typical weekday (a Tuesday with no holiday nearby), Saturday, Sunday. Each is a real date, shown as dd/mm/yyyy. |
| Times of day | 06:00, 09:00, 12:00, 18:00, 21:00 and 23:00, on a weekday, a Saturday and a Sunday: 18 runs. 12:00 is the baseline (09:00 is still rush hour). |
| Map aggregation | Hexagons from the H3 index at resolution 7 (5.16 km², edge 1.41 km; close to the 4 km² of the square cell it replaces). A hexagon takes the median R of the stations inside it, and is blank if it has none. Hexagons have equal distances to all six neighbours and near-equal areas, which a square grid does not, and H3 ids are comparable across countries (Phase 3). The hexagon is a map device, not a statistical area. **Consent given 19/12/2026:** the `h3o` crate is added as a dependency (pure Rust, no C toolchain), used only in the Rust crate, when the engine crate is created in Objective 2. It writes each hexagon's outline into the exported files, so the web app needs no H3 library. |
| Inequality measure | Gini coefficient of R(60) over hexagons *weighted by land area* (H3 areas are near-equal, and the weight is the part of the hexagon inside the country polygon; a hexagon with no station counts as R = 0 only if inside the country polygon). Reported nationally and per canton. It measures geographical, not population, equality; the note says so. |
| Boundaries for cantons and municipalities | swisstopo swissBOUNDARIES3D, as data under `boundaries/` (same source as ADR 0023). Licence checked before it is committed. |
| Origins, if the run is too slow | Decided by the Objective 2 spike: all stations, or places only, or an origin sample (one station per H3 resolution-8 hexagon). The spec does not assume the best case. |
| Published site | Unchanged. The Access page is live (API-served files), like the other pages since Sprint 07. The deploy question is separate (see the Phase 2 README). |

---

## Objectives

Each objective ships as its own PR, with `make ci` passing from `domains/ingestion/` (and the API and web domains where touched). An ADR is written when a decision is implemented, not before.

### Objective 1 – A Snapshot for the Current Timetable Year, and Places

* Download and process the snapshot for the timetable year that began on 13/12/2026 (Rust downloader, then the transform). Record run time and peak memory under the 3 GB cap.
* Pick the three dates (weekday, Saturday, Sunday) and check that each has full service: trips per date against the neighbouring weeks, to avoid a holiday or a strike-free outlier.
* `places`: the merge of stations into places, with a table `station_place` and the rules above. Tests on fixtures, and a report of how many stations collapse (national and per city), with a look at the ten largest merges and a random sample of fifty.

**Deliverable:** contract 4 Silver for the new year; `places`; three chosen dates with their trip counts.

### Objective 2 – Routing Engine

* **Spike first (two days, go/no-go):** a RAPTOR query on the national feed, in Rust, with time per query and memory recorded. From it, an estimate for all origins, 6 rounds and a 30-minute window, on the 16 available cores, and the decision on origins (see above). The estimate goes in the sprint's research note before the full run.
* Inputs: `pattern_stops`, `trip_times`, `service_days` for one date, `transfer_edges`. Pattern trips are sorted by departure at the first stop; trips that run past midnight are handled (times above 24:00:00 in GTFS).
* Output: for an origin and a departure time, the earliest arrival and the number of changes at every station.
* **Validation, the point of the objective:**
  * against a plain Dijkstra on a time-expanded graph of a small fixture, over random queries: the same earliest arrivals;
  * on invariants: R never falls when τ grows or when the window is widened; arrival never earlier than departure; every reached station has a journey that can be rebuilt leg by leg from the timetable;
  * against five journeys that the operator knows (for example Zürich HB to Bern, Basel SBB, Chur, Lugano and Interlaken Ost, at 12:00 on the weekday), compared with the published timetable, with the gaps explained.
* The engine takes a date, a window, and a list of origins; it writes parquet and a diagnostics file (queries, time, peak memory, reached stations).

**Deliverable:** the engine, its tests, and the validation report. ADR: the engine, the definition of T and R, and what is not modelled.

### Objective 3 – Reachability Dataset

* `reachability`: one row per origin station, date, time of day and τ in {30, 60, 90}, with R in places (median over the window) and the 10th and 90th percentile. Written to `data/silver/<source_id>/access/<snapshot>/`, atomically, like the cascade results.
* Baseline first: weekday 12:00. The other times and days are Objective 5.
* Sanity checks that fail the run: R(30) ≤ R(60) ≤ R(90); R(90) at most the places in the largest connected component; the top ten and bottom ten origins printed with names for a human to read.
* **Destination accessibility:** `destination_access`: one row per destination place, date, time of day and τ, with A (origin places that reach it, by the median rule above). Written in the same pass as `reachability`, from the same queries, with a check that the sum of A over destinations equals the sum of R over origins (every reachable pair is counted once from each side).
* **Network-wide measure:** the share of ordered place pairs reachable within τ, nationally and per canton (pairs whose origin is in the canton), per date and time. Pairs are (origin station, destination place): the sum of typical reach divided by the stations times the destination places, less each origin's own place. Only places in Switzerland are destinations; stations anywhere are origins.
* **The inequality measure** (hexagons, Gini, Lorenz curve data), nationally and per canton, with the resolution stated and tested for sensitivity (H3 resolutions 6, 7 and 8).

**Deliverable:** the dataset for the baseline, a diagnostics file, and a short table of the most and least connected stations.

### Objective 4 – Access Page and Heatmaps

* API: `/api/access/<file>` serves the exported files; `/api/access/origin` returns the places reached from one station, with arrival times (one engine call, under a second; the budget is checked).
* Web: an Access page under `domains/web/src/routes/access`. A country map of hexagons coloured by R at 30, 60 or 90 minutes, with a switch between *origin* (what can be reached from here) and *destination* (how many places reach here), and the network-wide share shown beside it. Every hexagon is coloured without picking anything; picking a station only adds its reach on top; a legend with the bin edges as numbers; a Lorenz curve and the Gini; click on a station for its reach as an isochrone, drawn as the set of reached stations coloured by travel time.
* **Colour:** a single-hue sequential palette that is legible without red and green, and the bin number printed in the legend as the second cue (the operator is colour-blind). Dates dd/mm/yyyy.
* The page states, on screen, what R counts and what it does not (stations as places, no first or last mile, jobs and population not weighed).

**Deliverable:** the page, for the baseline, with the heatmaps for the whole country.

### Objective 5 – Temporal Connectivity

* The engine runs for the full grid: 06:00, 09:00, 12:00, 18:00, 21:00 and 23:00 on a weekday, a Saturday and a Sunday. Trips that run past midnight and service days that spill into the next date are handled by the engine (Objective 2); 23:00 is where it shows.
* Derived tables, per station and per canton:
  * **Time of day:** R(60) at each time; R(21:00) / R(12:00) as the evening loss; R(06:00) / R(12:00) as the early-morning gap; the stations that reach almost nothing after 22:00 (R(60) at 23:00 under a stated floor).
  * **Day of week:** R(60) on Saturday and Sunday against the weekday, as a ratio.
  * **Last departures:** from the timetable, the latest departure of any trip from each station per day type, and the regions with the earliest. From the engine, the latest departure time from which a station still reaches at least 10 places within 60 minutes.
* The Access page gets a time-of-day and day-type control, and a map of the *difference* between two choices (a diverging palette, with the sign also printed in the legend).

**Deliverable:** the temporal dataset and the page controls. A research note with the first findings: which regions lose the most after 22:00, and how much Sunday differs.

### Objective 6 – Frequency, Mode Dependency and Underserved Places

* **Service frequency:** departures per hour by hour of day, per station and per municipality, from `trip_times` and `service_days` (timetable only, no routing). The lowest-frequency municipalities that still have any service.
* **Mode dependency, from the timetable:** per municipality and canton, the share of departures by mode (bus, rail, tram, ferry, cable, funicular). Municipalities and valleys where bus is the only mode, and those with a rail station but no daily rail service.
* **Poorest connectivity:** the stations and municipalities in the bottom decile of R(60) at 12:00, with a map and a table, and a check of what they share (mountain valleys? the border? one bus every two hours?).
* **A composite index, with its parts published:** reachable places at 30, 60 and 90 minutes, departures per hour, number of modes, operating hours, and changes needed to reach the ten largest places. The components are published as separate columns before any combined score, and the score's weights are stated and are not tuned to give a wanted ranking.
* Needs the municipality polygons for the whole country (Decisions).

**Deliverable:** the tables, a municipality layer on the Access page, and a research note. No population weighting.

### Objective 7 – Multimodal Dependency

A counterfactual experiment, not a disruption forecast: nobody removes every bus at once, and the note says so.

* The engine takes a mode filter (by `routes.mode` of each trip). Baseline reachability is rerun at 12:00 on the weekday for: all modes, without buses, without rail, without ferries, without trams and without cable and funicular.
* Per station and canton: R(60) with and without each mode, and the share of reachability that depends on the mode.
* **Bus as feeder:** places that reach a rail station within 15 minutes by bus, and how much of the country's rail reachability is on trips that start with a bus leg. Needs the engine to keep each journey's legs and modes (parent pointers, also used by Objectives 8 and 9).
* **Journeys that need more than one mode,** as a share of the earliest-arrival journeys to places within 60 minutes.
* **Bus-only places:** places that reach no rail station within 30 minutes, and places that depend on ferries or cable cars for their R.
* The most important multimodal interchanges: stations where the legs of the journeys switch mode most.

**Deliverable:** the dataset, a mode selector on the Access page, and a research note.

### Objective 8 – Vulnerability: Corridor Closures

A closure is a set of station-to-station edges (a corridor, found from the graph) and a day. Every trip that runs over any of them is cancelled for that day; trips that would continue past the corridor are cancelled whole, as a closure without short-turn services would. Nothing is modelled about dispatching, replacement buses or recovery in time.

* **The Zürich–Winterthur experiment,** in both directions, weekday, 12:00 and 18:00, and Saturday 12:00. Reported:
  * journeys that become impossible within 90 minutes, and those that need another route;
  * the extra travel time, as a distribution over origin-destination pairs, for the pairs that stay possible;
  * the loss of R(60) per station and canton, as a map;
  * the corridors that carry the diverted journeys (edges whose use grows most), and the stations that become more important to the diverted journeys.
* A closure runner for any corridor named by two stations or an edge list, so that further closures (Basel–Olten, Bern–Thun, the Gotthard base tunnel and the other main corridors) are a command and not a project. Ten are run and reported.
* **Alternative routes per station:** for each station, the fall in R(60) when its most-used edge is closed, and the number of stations whose R(60) falls by more than half. This replaces the quadratic cut search at national scale; the existing cut search stays for cities (resilience.py).
* **Bus-route cancellations and reduced frequency:** the engine takes a service reduction, either a route removed or every other trip removed from a route group. Run for two examples.
* **Interchange unavailability:** the engine takes a station and removes all changes at it (riding through is kept). Run for the ten stations with the highest betweenness.

**Deliverable:** the closure runner, the ten closures with their findings, a closures view on the Access page, and an ADR for the disruption model and its limits. Recovery over time is not modelled and is not claimed.

### Objective 9 – Journey Efficiency, Transfer Coordination and Scheduled What-Ifs

* **Journey efficiency:** for a set of about 50 places (the largest by departures, and a spread of smaller ones), the earliest-arrival journey between each pair at 12:00 on the weekday, compared with the straight-line distance. Reported as the ratio of the journey's average speed to the speed of a stated reference (not an invented "minimum time"), with the number of changes. It flags journeys worth a look and does not rank transport quality; terrain and the real route are not in the number.
* **Rail against bus:** for the same pairs, the earliest arrival with rail only, with bus only, and with everything.
* **Regions with poor direct connectivity to major cities:** the number of changes and the travel time from each station to the nearest of the ten largest places.
* **Transfer coordination:** for each station with at least two routes, for each arrival, the wait to the next departure on a *different* route, summarised as a median and a 90th percentile, and the share of earliest-arrival journeys whose change wait exceeds 15 minutes. The stations with the longest waits among those with at least four departures an hour. Swiss timetables are a pulse (*Taktfahrplan*); this finds the hubs where it does not hold.
* **Scheduled what-if:** one arrival is delayed by a chosen number of minutes (the Bern example: 8 minutes). The engine lists which onward connections from that arrival are still achievable, which are missed, the alternative journeys and their extra travel time, and whether the next connection is affected. These are *potential* missed connections from the timetable; whether a passenger missed one is not in the data.

**Deliverable:** the tables, the what-if runner, and a research note.

---

## Scope and Risk

Time is not a reason to cut anything in this sprint. Sprint 07 planned three weeks and took five days. Every objective above is committed, and what is not in the sprint is not in it because the data cannot support it (see Out of Scope), not because it is large.

* **Order,** by dependency: 1, 2, 3, 4, then 5, 6, 7, 8 and 9. Objectives 5 to 9 all run on the engine and are independent of each other.
* **Objective 1** is a prerequisite. If the new snapshot is not published or its feed is broken, the sprint runs on the old year and every output says so on the page.
* **The main risk is run time, and it changes the method, not the scope.** A RAPTOR search over a national timetable is tens to hundreds of milliseconds per origin. With 35,699 stations, a window of 6 departures, 6 rounds and 18 time and day cells, plus the mode and closure reruns, a single core was estimated at many days. **Measured in the Objective 2 spike (19/12/2026): all 34,735 stations at 6 departures take 28 s on 16 threads at 290 MB, so the 18 cells take about 8.5 minutes and every station is an origin.** The levers below stay as a record of the fallbacks, none of which is needed: places-only origins, a range query that shares work between a window's departures, the 16 cores, and for the experiments an origin sample (hexagons at resolution 8) rather than every station. Any such sampling is stated beside the number it affects. The 3 GB cap holds: the timetable for one date is hundreds of MB, and each thread keeps a small label array.
* **The second risk is meaning.** R counts places, not jobs, schools or hospitals. A mountain station with one hourly train to a big city may rank above a suburban stop with many local buses. The note says this plainly, with examples, and does not call the result "access to opportunities".
* **The third risk is the disruption model.** A closure that cancels whole trips overstates the loss on lines that would short-turn, and ignores replacement buses. Results are labelled as upper bounds on the loss.
* **A slip is recorded in this spec when it happens,** not in a carryover note afterwards.

---

## Out of Scope

Excluded because the data in hand cannot support them:

* **Observed reliability:** persistent delays, delays by time of day, interchanges exposed to incoming delay, and delay propagation measured on real operation. There is no GTFS-RT data in the system (ADRs 0007 and 0008 were never built; real time is deferred). Objective 9 gives scheduled what-ifs only.
* **Recovery speed after a disruption:** nothing in the feed or the model describes restoration over time.
* **Weights for population, jobs, healthcare or education:** need the BFS hectare grid and an enterprise register, which are not in the repository. The first two kinds of conclusion (network, accessibility) are made; the socioeconomic kind is not.
* **First and last mile:** walking from any address, bike or car; the feed only describes walking between stations.
* **Whether a passenger actually missed a connection:** needs observed transfers.
* **Cross-border journeys** beyond the feed's own foreign stops.

Excluded because they belong to other work, and stay in the Phase 2 backlog in the [Phase 2 README](../!README.md): the published, static site; the operator and tariff-network mapping; how Zürich connects to the rest of the country (gateways, cut sets).

---

## Success Criteria

* Each objective's PR passes `make ci`, with updated docs and an accepted ADR where one is required.
* The engine's earliest arrivals equal a reference Dijkstra on the fixture, over a stated number of random queries, and the five known journeys agree with the published timetable, or each gap is explained.
* Destination accessibility is on disk next to origin reachability, with the pair-count check passing; the page switches between the two, and the notes say they are not symmetric.
* Reachability for every origin (or the stated sample) is on disk for all 18 time and day cells, with run time and peak memory recorded under the 3 GB cap.
* The Access page shows the country at 30, 60 and 90 minutes for any cell, and a click on a station shows its reach in under a second.
* Evening, early-morning and weekend differences are shown for the whole country, per canton.
* Reachability without each mode is published next to the baseline.
* Ten corridor closures are run, including Zürich–Winterthur, each with the journeys lost, the extra time and the diverted corridors.
* The page and the notes state what each number measures and what it does not, and label the closure results as upper bounds.
