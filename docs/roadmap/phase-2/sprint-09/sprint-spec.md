# Sprint 09 Specification (Draft)

> **Status: draft.** No dates are set. The sprint is a set of offshoots of Sprint 08: each idea below comes from reading the Sprint 08 results (reachability, the hexagon heatmaps, the land-area-weighted Gini) and asking what they leave unexplained. Nothing here is committed until Sprint 08 closes and the operator confirms the scope. Data sources are named as candidates and each one needs its reference year, resolution, licence and population definition checked before use.

## Sprint Information

* **Period:** not set
* **Phase:** 2, Switzerland
* **Theme:** Geographically contextualised accessibility. How well does the network serve the people who live here, and how much of what the maps show is explained by terrain, land use and settlement?
* **Branch:** one branch and one PR per objective
* **Prerequisite:** Sprint 08 closed, in particular Objective 3 (reachability dataset) and Objective 5 (temporal connectivity).

---

## Sprint Goal

Sprint 08 says *where* the network reaches. It weighs every hexagon by land area, so a valley with a few hundred residents counts the same as a city quarter, and it cannot say whether a low R(60) is a failure of the network or the price of the terrain. This sprint adds the missing context and answers two questions:

1. **Who is served?** For the resident population, how many places can people reach within 30, 60 and 90 minutes, and what share of the population lives where that number is low?
2. **What would we expect?** Given population, terrain, land use and distance to the centres, how much accessibility is a region expected to have, and which regions fall well above or below that?

```text
Sprint 08 reachability on H3 resolution 7
    ↓
+ Resident population (BFS grid) → population density, population-weighted accessibility
    ↓
+ Terrain and land use → one spatial feature table, one row per hexagon, with provenance
    ↓
Population against accessibility: four conditions, and shares of people
    ↓
Expected accessibility and its residual, validated across regions
    ↓
(Later sprint) Simulation of network changes
```

The Access page gains a population layer, a population-weighted summary per canton and a residual map. A research note states what the numbers do and do not mean, in particular that a negative residual is not evidence of under-investment.

---

## Background

Sprint 08 excluded population on purpose: "Weights for population, jobs, healthcare or education need the BFS hectare grid ... which are not in the repository" (Sprint 08, Out of Scope). The first results make the cost of that choice visible: a statement such as "Obwalden has a median R60 of 17" describes the land, not its residents. The statement a reader can use is "X% of Obwalden's residents live where fewer than N places are reachable within 60 minutes".

Two further observations from the Sprint 08 results shape the sprint:

* **Low accessibility has several different causes.** A mountain valley with scattered settlements, a mid-sized town with a poor service and a dense suburb behind a barrier can all show the same R(60). The Sprint 08 maps cannot tell them apart.
* **This is the first step into spatial analytics.** The project already uses H3, boundaries and point-in-polygon location. This sprint adds raster inputs, areal interpolation and projections. The transport network stays the analytical backbone; geography is context for it, not a replacement. The sprint does not build a general GIS platform.

---

## Decisions Required Before Starting

| Decision | Recommendation |
| --- | --- |
| Population source | The Federal Statistical Office (BFS) hectare-based population grid of the resident population, in preference to municipality totals: H3 resolution 7 cells (5.16 km²) are far finer than municipalities. Check the reference year, that it is the permanent resident population, the licence, the handling of small counts (the grid is perturbed or suppressed for small values) and the grid's coordinate system before anything is committed. |
| Spatial unit | The Sprint 08 H3 resolution 7 grid, unchanged, so that every Sprint 08 output joins without rework. Resolutions 6 and 8 are kept as a sensitivity check, as in Sprint 08 Objective 3; resolution 8 (0.74 km²) is the first finer target for population and accessibility, compared against 7 for the accessibility distribution and the population-weighted distribution. Accessibility is computed at the origin level and then aggregated, not subdivided from a coarser cell. Gini values are not compared across resolutions without a statement of the scale effect, since a finer grid separates more unserved area. The source grid cells are kept; H3 is an aggregation, not a replacement. |
| Assigning grid cells to hexagons | Hectare cells are assigned to the hexagon that contains their centre point. At 1 ha against 516 ha a hexagon holds about 500 cells, so the boundary error is small; it is measured, not assumed. |
| Which accessibility figure a hexagon carries | The median R over the stations in it, as in Sprint 08. A hexagon with residents and no station has no R of its own; it is a reported category, not zero. The first version assigns it the R of the nearest station within a stated distance, and the note says how many residents that affects. This is an approximation: the stronger method is Objective 3. |
| Dependencies | Needs the operator's consent (AGENTS.md section 2) for any of: a raster reader (Rust `tiff`/`gdal` or Python `rasterio`), `geopandas`, and a machine-learning library. The recommendation is to try the existing stack first (Rust and DuckDB with its spatial extension for vector work; Polars for tables) and ask only for what is missing, one library at a time. QGIS is used by hand to inspect data and is not a repository dependency. |
| Projections | All distance and area work in the Swiss projected system (LV95, EPSG:2056); WGS84 only for H3 and the web. Each dataset states its CRS in its provenance. |
| Model scope | Descriptive and predictive modelling only. The sprint makes no causal claim about infrastructure. |
| Validation of any model | Spatial blocks (for example whole cantons or large H3 resolution 3 parent cells held out), never a random split of neighbouring hexagons, which leaks through spatial autocorrelation. Transfer between countries is a Phase 3 test, not a claim here. |
| Infrastructure features in the model | Two variants, both published: one with only the exogenous features (terrain, land use, population, distance to centres), and one that adds railway and road density. The second predicts well but partly learns the network from the network. Residuals are interpreted from the first. |

---

## Objectives

Each objective ships as its own PR, with `make ci` passing from `domains/ingestion/` (and the API and web domains where touched). An ADR is written when a decision is implemented, not before.

### Objective 1 – Population Layer

* Ingest the BFS population grid as data under the Silver layer, keeping the source cells and recording the reference year, licence and CRS in its provenance.
* Aggregate to H3 resolution 7: residents, land area (the part inside the country polygon), and density in residents per km². Checks that fail the run: the hexagons' residents sum to the grid's total within a stated tolerance; no hexagon has a negative count; the national total matches the published BFS figure for that year.
* Report the effect of the grid's small-count protection on the hexagon totals, and how many hexagons have residents but no station.

**Deliverable:** the population-by-hexagon table with provenance, and a validation report.

### Objective 2 – Population-Weighted Accessibility

* Join the Sprint 08 `reachability` baseline (weekday 12:00) to the population table.
* Compute, nationally and per canton, for τ in {30, 60, 90}:
  * the **population-weighted mean accessibility**, A_pop = Σ(P_h · R_h) / Σ P_h, next to the land-weighted figure Sprint 08 reports, so that the difference between the two is itself a result;
  * the **share of residents below a threshold** (for example fewer than 100 reachable places within 60 minutes), with the threshold stated and a sensitivity range;
  * a **population-weighted Gini and Lorenz curve** next to the land-weighted one.
* **Four conditions per hexagon:** population density and accessibility each split at a stated cut (the national median, and a second pair of cuts as sensitivity), giving high/high, high/low, low/high and low/low. A bivariate map with the numbers printed in the legend and a second cue besides colour, as in Sprint 08.
* **Three questions answered with tables, not adjectives:** what share of the population lives where fewer than N places are reachable within 60 minutes; which cantons have the widest gap between where people live and where the network reaches; and, using Sprint 08 Objective 5, whether dense areas lose disproportionately in the evening and at weekends (R(60) at 21:00 and Sunday against 12:00 weekday, by population-weighted ratio).
* Provision for the second method: the same measures are computed from the residents' side later (Objective 3) and the two are compared.

**Deliverable:** the dataset, the bivariate and population-weighted views on the Access page, and a research note with the first findings.

### Objective 3 – Residential Access (Spike, Go/No-Go)

The approximation in Objective 2 gives every resident of a hexagon the hexagon's median station reach. It is wrong where the stations sit at one edge of a large hexagon and the residents at the other.

* **Spike first:** for each populated hectare cell, find the stations within a stated walking distance (a straight-line radius, with a detour factor stated, since the feed has no street network) and the walking time to each. Resident access is then the best R over the stations reachable on foot within a stated time, with the walk added to the journey time T. The spike compares two ways of getting from a cell to a station: the straight-line radius with a detour factor, and, if the operator consents to adding OpenStreetMap pedestrian data and any routing dependency, a pedestrian graph (footways, paths, pedestrian streets, access restrictions) with bounded shortest-path searches from the cell. The pedestrian graph stays separate from the GTFS graph. Neither version assigns a resident to the nearest station only: the cell takes the best journey over every station within the walking limit. Terrain-aware walking speeds are not in this sprint. The spike says whether the straight-line version is good enough to publish.
* Compare with Objective 2: how many residents change category, and in which regions. Report this as a measure of how much Objective 2 can be trusted.
* The spike ends with a decision recorded in this spec: publish the cell-level measure, keep it as a check, or drop it.

**Deliverable:** the spike report, and if the decision is to publish, the cell-level dataset and the comparison.

### Objective 4 – Terrain and Land Use

* **Terrain:** from a national elevation model (swisstopo's, licence to be checked), per hexagon: mean and maximum elevation, elevation range, mean and maximum slope, and a ruggedness index (a stated formula, the standard deviation of elevation within the hexagon is the simplest). Computed in LV95, with a note on the model's resolution against the hexagon's.
* **Land use:** from the BFS land-use statistics, or the swisstopo topographic landscape model if it carries the classes better: the share of built-up, agricultural, forest, water and unproductive land per hexagon, and the share of land that is settleable (not water, not unproductive).
* **Settlement structure:** the number of populated hectare cells and the share of residents living in the largest cluster of cells in the hexagon (how dispersed the settlement is). Built from Objective 1, not from a new source.
* **Distance to centres:** the straight-line and the Sprint 08 shortest-travel-time distance from each hexagon to the nearest of the ten largest places.
* Per feature: a unit, a source, a year and a count of hexagons with no value, all in the table's metadata.

**Deliverable:** the terrain, land-use and settlement columns, with a short report that checks the values against known places (a lake hexagon, a high Alpine hexagon, Zürich's core).

### Objective 5 – Infrastructure Feasibility Features (Exploratory)

Terrain alone does not say how hard a railway is to build. This objective collects what national open data supports, and drops what it cannot.

* Candidates: geological units, landslide and flood hazard maps, protected areas, river and lake crossings between a hexagon and its neighbours, and existing road and rail corridors. For each, a data check first: is it open, national in coverage, current, and in a form that can be turned into a per-hexagon number?
* Each feature that passes is added to the feature table. Each that fails is listed with the reason, in the research note, so that nobody assumes it was considered and rejected on its merits.
* All features are proxies for the physical difficulty and environmental exposure of building, not for cost. The note says so, and that cost needs engineering and project data this project does not have.

**Deliverable:** the passing features in the feature table, and a table of every candidate with its outcome and reason.

### Objective 6 – The Spatial Feature Table

* One table, one row per H3 resolution 7 cell, assembled from Sprint 08 (reachability at each time and day, frequency, mode shares, Gini inputs) and Objectives 1, 4 and 5. Columns are grouped by family (geography, land use, demographics, infrastructure, transport analytics, service characteristics), each with source, reference year and CRS recorded in a metadata table beside it.
* Written to `data/silver/` with the same atomic-write and manifest rules as the reachability dataset, separate from the canonical network: it is derived, can be rebuilt, and is not an input to the transport model.
* The source rasters and vectors stay on disk at their original resolution and are not discarded after aggregation. A finer unit later should not need a new download.
* Checks: no duplicate cells; every Sprint 08 hexagon with a station is present; no feature is constant; a correlation table is written so that columns that duplicate each other are visible.

**Deliverable:** the table, its metadata and a data dictionary under `docs/`.

### Objective 7 – Expected Accessibility and Residuals

* **First, description.** Which features correlate with R(60) and R(90), nationally and within terrain classes (lowland, hills, Alps), with the plots to show where the relationship changes. A simple, interpretable baseline model (a regularised linear model on a few features) before anything else.
* **Then prediction.** A more flexible model, only if the baseline leaves structure unexplained and a library has been approved. Target: R(60), with R(30) and R(90) as secondary targets. The two feature sets from the Decisions table.
* **Validation by spatial blocks:** error and bias per held-out block, compared with a random split to show how much the random split would have flattered the result. If the gap is large, that is a finding about autocorrelation and is reported as one.
* **Residual:** R(60) actual minus R(60) expected, mapped, with the largest positive and negative residuals listed and looked at one by one against a map and the timetable. A residual is a hypothesis to investigate, not a ranking: a negative residual means *less than the model predicts from these features*, not under-investment.
* **Clustering and anomaly view (optional, if time remains):** a grouping of hexagons into regional profiles on the feature table without the target, and which profile each large residual belongs to.

**Deliverable:** the baseline and the (optional) flexible model with their validation, the residual layer on the Access page, and a research note that says what the model cannot show (causation, intent, cost).

---

## Scope and Risk

* **Order,** by dependency: 1, then 2 and 4 (independent of each other), then 3 (needs 1 and the engine), 5, 6, then 7. Objective 6 collects the others; Objective 7 needs it.
* **The main risk is the meaning of the population figure.** The grid is perturbed or suppressed for small counts, shows residents and not workers, tourists or commuters, and in a tourist valley the resident population understates the people the network carries. The note says this, and the page states the reference year.
* **The second risk is the hexagon approximation,** which Objective 3 measures rather than ignores.
* **The third risk is over-reading the model.** Infrastructure and population shape each other over decades. The sprint therefore publishes two feature sets, validates by spatial blocks, and does not describe a residual as a deficit. No causal claim is made, and "what would happen if we built X" is for the later simulation sprint.
* **The fourth risk is data availability for feasibility features** (Objective 5). Failing the data check is an acceptable result; shipping a feature with an unclear licence or year is not.
* **New dependencies** are not added without consent (see Decisions). If a needed library is declined, the objective is done with the existing stack or recorded as not done here.
* **A slip is recorded in this spec when it happens.**

---

## Out of Scope

* **Infrastructure simulation:** a new corridor, a new station, doubled frequency, and the improvement per unit of geographical difficulty. The routing engine already supports modified timetables (Sprint 08 Objectives 8 and 9), so this follows naturally once the feature table exists, as a later sprint.
* **Causal claims** about why infrastructure was built where it was, or where it should be.
* **Jobs, education and healthcare as destinations,** which need registers not in the repository. Population is the only demand measure here. Employment density and tourism intensity are candidate features for a later version.
* **Construction cost estimation.**
* **Cross-country transfer of the model,** which belongs to Phase 3.
* **Spatial statistics beyond what Objective 7 needs** (formal spatial autocorrelation tests, hotspot analysis): a later addition if the residual map suggests clustering worth testing.
* **Terrain-aware pedestrian routing and a full first and last mile** (gradients, surfaces, stairs, seasons). Objective 3 compares a straight-line version with at most a plain pedestrian graph.
* **Operator mapping, Zürich's connection to the country, national analytics and the deploy decision,** which the Phase 2 README planned for Sprint 09 and which move to Sprint 10 (see the Phase 2 README).

---

## Success Criteria

* The population table sums to the published national figure for its year within the stated tolerance, and carries its source, year, licence and CRS.
* Population-weighted accessibility, the share of residents below the threshold and the population-weighted Gini are published nationally and per canton, next to the land-weighted figures.
* The four-condition map and the three questions of Objective 2 are answered with tables on the Access page and in a research note.
* The residential-access spike ends in a recorded decision, with the number of residents who change category.
* The feature table has one row per hexagon, with every column's source, year and CRS in its metadata, and the source rasters and vectors are kept.
* Every Objective 5 candidate has a recorded outcome.
* Any model is validated by spatial blocks, reported against a random split, and published with two feature sets. Residuals are described as differences from expectation, with the limits stated on the page.
* No dependency is added without recorded consent, and every new dataset has its licence checked before it is committed.
