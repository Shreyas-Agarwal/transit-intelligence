# ingestion.transform

Bronze → Silver transform pipeline for GTFS static snapshots. Plain Python +
Polars — no DuckDB, no SQLMesh; this stage doesn't need a DAG engine or a
tabular query planner, just per-snapshot dataframe checks and Parquet writes.

## What this is

One transformation pipeline (`transform_snapshot`, in `pipeline.py`), run
against whichever snapshots an execution mode supplies (`snapshots.py`):

* **`latest`** (default) — the single Bronze snapshot `data/bronze/<source_id>/static/latest`
  points at. Normal operation.
* **`replay`** — every retained Bronze snapshot, oldest first. Historical
  reconstruction / static-evolution analysis.

`transform_snapshot` doesn't know which mode invoked it — mode only decides
*which* snapshots get supplied, never *how* a snapshot is transformed. Adding
a new execution policy (a specific version, a range, since-version, ...) means
adding a new iterator, not touching the pipeline.

For each snapshot, `transform_snapshot`:

1. Loads every Parquet table the Bronze snapshot contains (`pipeline.py`).
2. Validates and conforms them (`validate.py`, `reliability.py`) and writes the diagnostics.
   A snapshot that fails stops here: no Silver output is written for it.
3. Builds the national Silver tables (`national.py`; `partitions.py` for `stop_times`) —
   no region, no subset ([ADR 0021](../../../docs/architecture/adr/0021-region-free-national-silver.md)) —
   and publishes every artifact to `data/silver/<source_id>/static/<version>/`, advancing `latest` (`silver_paths.py`) —
   the same directory-per-version + `latest`-symlink convention Bronze uses.
4. Derives the canonical transit graph (`graph.py`, see below) from that
   *same* snapshot's tables and publishes it to
   `data/silver/<source_id>/graph/<version>/`, advancing its own `latest`
   (`silver_paths.py:graph_root`) — same layout, separate root. This step is
   isolated from step 3: if graph construction or publishing fails, the
   already-written static Silver output is unaffected, and
   `latest` of the graph is simply left pointing at whatever it pointed
   at before (see `TransformResult.graph_path`/`.graph_row_counts`, both
   `None` on graph failure).

It has no knowledge of loading, SCD Type 2 persistence, PostgreSQL, or any
other downstream consumer — that's out of scope for this stage.

### The Silver data contract

Types and keys come from [ADR 0015](../../../docs/architecture/adr/0015-transit-network-representation-and-silver-data-contract.md);
what happens to defects, identity and suitability from
[ADR 0016](../../../docs/architecture/adr/0016-silver-reliability-model.md). The contract version
is `4`. In brief:

* **Typed** (`contract.py`). Bronze is raw strings; Silver has `Float64` coordinates,
  `Date`s, `Boolean` weekday flags, small ints, and GTFS times as `Int32` **seconds since
  the service-day start** in `*_secs` columns (hours may exceed 24, so never a clock time).
* **Defects** (`reliability.py`). A row with no identifier is quarantined; an unusable value is
  nulled and the row kept; a broken reference is kept and marked in `<column>_state`; a trip with
  a hole in its stop order is marked `sequence_state = broken` and contributes no edges; a service
  with an unusable calendar row is `calendar_state = incomplete`.
* **Limits** are per table and field (`REJECT_LIMITS`). Above one, the snapshot is rejected and
  `latest` stays put. Structural failures and conflicting primary keys reject at any count.
* **Conservation.** `rows_bronze = rows_conformed + rows_quarantined + rows_deduplicated` for
  every Bronze table, checked on each run and recorded in the manifest.
* **Identity** (`ids.py`, `identity.py`). Natural ids are never rewritten — GTFS-RT refers to
  them. `stop_key`, `station_key`, `line_key`, `edge_key` are derived 53-bit keys.
  `identity_map.parquet` records which external id means which station or line;
  `identity_aliases.csv` keeps a station's identity across a renumbering or merge.
* **Unknown columns** are preserved and listed. A source column using a name the pipeline
  reserves is kept as `src_<name>`.
* **No region.** Silver is national; a city is a view over it (`city.py`, `city_view.py`,
  `cities.toml`, [ADR 0023](../../../docs/architecture/adr/0023-city-list-and-city-view.md)).
  The web export and the delay sweeps take a city too.
* **Source namespace** (`source.py`): `source_id` (`ch-opentransportdata`, or `GTFS_S_SOURCE_ID`) is in
  every path and hashed into every derived key.

### Diagnostics (`data/silver/diagnostics/<version>/`)

Written for rejected snapshots too.

```text
checks.parquet     one row per check: severity, table, field, disposition, counts, ratio, limit
records.parquet    provenance for affected records (first 1,000 per check)
manifest.json      snapshot id, source feed, contract and transform versions, commit,
                   input and configuration hashes, outcome, row conservation
suitability.json   accepted snapshots: suitable / degraded / unsuitable per use, with reasons
```

```python
import polars as pl

pl.read_parquet("data/silver/diagnostics/*/checks.parquet").filter(pl.col("severity") != "info")
```

**Check `suitability.json` before using a snapshot.** Accepted does not mean fit for every use.
The graph is not published when network construction is `unsuitable`.

### Silver artifacts (`data/silver/<source_id>/static/<version>/`)

```text
stops  stations  trips  routes (+mode, line_key)  identity_map  service_days
calendar* calendar_dates* agencies* frequencies*
stop_times/bucket=00.parquet … bucket=31.parquet
patterns  pattern_stops  station_patterns  station_pattern_stops  trip_times/bucket=00.parquet … bucket=31.parquet
contract.json   suitability.json   quarantine/*
```

\* only if the Bronze snapshot had that table. `stops` is every identifiable Bronze stop, with
`location_state`, `station_id`, `station_id_basis`, `station_key`, `stop_key`. `stop_times` is typed, marked with
`*_state` columns and stored in 32 trip buckets: a trip's rows are in one file, readers read the files and never
recompute the bucket. `service_days` is `(service_id, date)` for every date a service runs
(`calendar` + `calendar_dates` exceptions expanded, `service_calendar.py`).

**Journey patterns** ([ADR 0022](../../../docs/architecture/adr/0022-journey-patterns.md), `patterns.py`):
`patterns` (one row per ordered list of platforms), `pattern_stops` (pattern, position, `stop_id`),
`station_patterns` / `station_pattern_stops` (the same lists as stations, linked by `station_pattern_key`)
and `trip_times` (a trip's pattern and its arrival and departure seconds as lists aligned to it). A trip with
a hole in its stop order gets none and is counted in `contract.json`. Check that nothing is lost:

```bash
uv run python -m ingestion.transform.verify_patterns [version]   # rebuilds every trip from patterns
```

### The transit network (`data/silver/<source_id>/graph/<version>/`)

Built by `graph.py` from the same snapshot (same versioned + `latest` layout, always derived
from the version being processed). The canonical model is the **station graph**:

```text
nodes.parquet               one row per station a trip calls at
edges.parquet               directed (source_station, target_station, mode): trip/route/line counts,
                            avg_daily_trips, mean_runtime_s, distance_m, edge_key
edge_geometry.parquet       (edge_key, geometry_source, coordinates [lon, lat], length_m), one row per edge
edge_weights.parquet        (edge_key, dow 1-7, band, trips_per_day, implied_average_headway_min)
transfer_edges.parquet      walking links between different stations (min_transfer_time_s)
node_metrics.parquet        degree, strength, PageRank, betweenness, connected components
busiest_corridors.parquet   top 200 station pairs by average daily trips
places.parquet              stations merged into places by name and distance, or a short feed transfer
                            (place_id, place_name, place_lat/lon, n_stations, n_stops, span_m)
station_place.parquet       (station_id, place_id): every station is in exactly one place
contract.json               versions, boundary, row counts, diagnostics, warnings
suitability.json            what this snapshot is fit for
```

* **Station roll-up** (`stations.py`): `station_id = coalesce(didok, parent_station, stop_id)`.
  A hop between two platforms of one station is not an edge.
* **Geometry** (`geometry.py`,
  [ADR 0017](../../../docs/architecture/adr/0017-edge-geometry.md)): straight station-to-station
  lines in GeoJSON coordinate order. A `GeometrySource` can replace individual lines (the seam for
  road- and rail-following geometry); edges it omits or draws wrongly stay straight.
* **No invented links**: a trip with an unusable `stop_sequence`, or one sequence number naming
  two stops, contributes no edges (`broken_sequence_trips` in `diagnostics`).
* **National**: every hop between two stations is an edge; there is no region cut.
* **Weights** (`edge_weights`): for each `(edge, weekday, time band)`, the average number of trips
  per day over the service calendar — Σ over services of trips × the dates that service runs
  that weekday ÷ the dates of that weekday with any service. Bands by source departure hour:
  `night` 0–6, `am_peak` 6–9, `midday` 9–16, `pm_peak` 16–19, `evening` 19–24; headway is
  band minutes ÷ trips per day: a service intensity, not the interval between departures.
* **Analytics** (`analytics.py`): degrees, PageRank, weak/strong components, shortest-path
  validation on deterministic samples (edges are one hop; triangle inequality), and betweenness
  (exact up to 2,000 stations, a deterministic pivot sample above — recorded in `diagnostics`).
* **Structure check** (`graph.structure_info`): one node per station, one edge per station pair and
  mode, every edge and transfer ends at a node. A breach raises, so the graph is not published.
  National counts: [research/national-network.md](../../../docs/research/national-network.md).

### Cities (`data/silver/<source_id>/city/<city>/<version>/`)

`cities.toml` lists the cities, each with a boundary: a box, a swisstopo municipality polygon
from `boundaries/` (fetched with `tools/fetch_boundaries.py`), or a union of those.
`python -m ingestion.transform.city_view zurich [--version V]
[--rebuild]` cuts one out of the latest national snapshot: its stations (inside and boundary),
edges, weights, transfers, hubs, trips per weekday, `node_metrics` with exact betweenness, busiest
corridors, and suitability judged on its own trips. Under 4 s and 1 GB for a city.

## Running it

```bash
uv sync

uv run python -m ingestion.transform            # latest, default
uv run python -m ingestion.transform latest
uv run python -m ingestion.transform replay
uv run python -m ingestion.transform --version gtfs_fp2026_20260801   # one specific snapshot

# Export a city's view of the latest graph for the web app (domains/web). Refuses an outdated
# snapshot, or one unsuitable for network construction in that city.
uv run python -m ingestion.transform.export_web zurich basel bern lausanne geneve interlaken switzerland \
  --map-only switzerland \
  --out ../../web/static/data --facts ../../web/src/lib/facts.json

# How did the region's timetable change between two transformed snapshots?
uv run python -m ingestion.transform.compare gtfs_fp2026_20260801 gtfs_fp2026_20261210
uv run python -m ingestion.transform.compare first last
```

`compare` (`compare.py`) writes `data/silver/<source_id>/compare/<old>__<new>/` — a `report.md`, a
`summary.json` and Parquet tables of every changed station, line, edge and trip, plus daily
service volume over the dates both timetables cover. Both snapshots must be transformed under
the same contract/boundary first; mixed contract versions are refused.

Exit code is non-zero if any processed snapshot failed validation.

## Python API

```python
from ingestion import transform

results = transform.run(mode="latest")  # or mode="replay"
for r in results:
    if not r.validation.passed:
        print(r.snapshot.version, r.validation.failures)
    else:
        print(r.snapshot.version, "->", r.silver_path, r.artifact_row_counts)
        if r.graph_path is not None:
            print(r.snapshot.version, "-> graph ->", r.graph_path, r.graph_row_counts)
```

`graph_path`/`graph_row_counts` are `None` whenever `validation.passed` is
`False` (no snapshot to build a graph from), and also — independently — if
graph construction or publishing itself failed for an otherwise-valid
snapshot; the static Silver fields above are unaffected either way.

## Configuration

* `GTFS_S_RAW_DIR` — where Bronze snapshots are read from. Defaults to
  `<repo_root>/data/bronze/<source_id>/static`, same as the Rust `ckan` downloader
  (`domains/ingestion/extract/ckan/src/config.rs`).
* `GTFS_S_SILVER_DIR` — where Silver static snapshots are written. Defaults
  to `<repo_root>/data/silver/<source_id>/static`.
* `GTFS_S_SILVER_GRAPH_DIR` — where Silver graph snapshots are written.
  Defaults to `<repo_root>/data/silver/<source_id>/graph`.
* `GTFS_S_SILVER_DIAGNOSTICS_DIR` — where diagnostics are written. Defaults to `diagnostics`
  beside the static output.
* `GTFS_S_IDENTITY_ALIASES` — the alias file. Defaults to `identity_aliases.csv` here.

## Memory budget

The nationwide feed is large — `stop_times` ~50M rows, `calendar_dates` ~9.4M,
`trips` ~3M, every column a string — so the pipeline is built to run in about
**3 GB**, not to load the feed into memory:

* Tables are `scan_parquet` `LazyFrame`s (`pipeline._load_tables`), never read up
  front; each stage reads only the columns it needs and collects with the
  streaming engine. Loading everything eagerly peaks above 7 GB before any work.
* `stop_times` is written, and read back, one trip bucket at a time (`partitions.py`,
  `N_BUCKETS = 32`). A trip's rows all land in one bucket, so consecutive-stop pairing is exact;
  sorting all ~50M rows at once needs ~7-8 GB.
* `service_days` is expanded and written in 16 groups of services (`national.write_service_days`);
  expanding every service of the country in one frame is killed at 3 GB.
* The graph folds each bucket into running edge and weight totals (`graph._fold_edges`) instead
  of keeping one table per bucket, which grew by ~110 MB a bucket and was killed even at 6 GB.
* The step logs resident and peak memory at each phase (`runlog.memory_note`).

Measured on the 2026-12-10 national feed (49,754,822 `stop_times`, 3,051,851 trips): 3 min 15 s
wall and **2.69 GB peak RSS**, run under a 6 GB cap. Stage peaks: tables 2.34 GB, `service_days`
2.61 GB, graph 2.69 GB. To verify after
changing any of this, run under a hard cap so an overrun kills only the
process, not your desktop:

```bash
systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0 \
  uv run python -m ingestion.transform latest
```

## Weak points

`export_web` also works out, for every day type, time band and walking limit, which station or link
closures cut others off (`resilience.py`). The rules are in
[network resilience](../../../docs/design/network-resilience.md).

The home page quotes a few of these results from `facts.json`: the weekday weak points with walks up
to 250 m (`weak_points`) and, when delay experiments exist, how often a 5 or 8 minute hold makes no
other trip late (`holds`).

## Delay cascades

`uv run python -m ingestion.transform.cascade_sweep --city zurich --date 2026-12-09` holds every trip at every
stop it leaves inside the city between 07:00 and 08:00, once for 3, 5 and 8 minutes, and records
what that does to other trips. It reads the latest static Silver snapshot and writes `runs.parquet`,
`stations.parquet` and `summary.json` to `data/silver/<source_id>/cascade/<city>/<snapshot>/<date>-<hour>-<name>/`.

The rules are in `ingestion/transform/cascade.py`. A late vehicle delays others in three ways:

* vehicles behind it on the same stretch between two stops cannot pass it (tram, train and
  funicular whatever the line; bus within its own line);
* it keeps a platform that another vehicle is due at, where a platform holds as many vehicles as the
  timetable itself ever puts there at once;
* the next trip of its block cannot start until it has arrived.

With no delay injected nothing is late. The dwell, clearance, layover and headway times are
assumptions (`--occupancy`, `--clearance`, `--min-dwell`, `--min-layover`, `--headway`, in seconds;
`--name` keeps the outputs apart). Track layout, junctions, signalling, passenger demand and
dispatching are not modelled, so use the results to compare places and trips, not to predict minutes.

`uv run python -m ingestion.transform.cascade_experiments --city zurich --date 2026-12-09` runs that sweep for
each hour from 06:00 to 22:00, with delays of 10 to 30 minutes at 07:00 and 11:00 as well. It writes
`runs.parquet`, `stations.parquet` and `experiments.json` to
`data/silver/<source_id>/cascade/<city>/<snapshot>/<date>-experiments/`: the same holds at different hours, early
against late along a trip, how the effect grows with the delay, and where delays do the most from
against where the lateness lands. It takes about seven minutes on three workers.

When experiments exist for the city and snapshot, `export_web` also writes the Delays page's files:
`delay_calls.parquet`, `delay_trips.parquet`, `delay_stations.parquet` and `delay.json` (the day of
the latest experiments, the assumptions and the profiles).

## Routing input (`access_bundle`)

`uv run python -m ingestion.transform.access_bundle 2027-01-19 [--version V]` writes the flat tables
the Rust routing engine reads for one service date, under `data/silver/<source_id>/access/<version>/timetable/<date>/`
(stations, routes, trips with times shifted across midnight, frequency templates expanded, transfers). The engine,
`domains/ingestion/extract/access`, is described in [ADR 0024](../../../docs/architecture/adr/0024-routing-engine.md):
`access run <folder> --out <folder>` for every origin over a window, `access journey` for one journey.

## Reachability dataset (`access_dataset`) and its export

`uv run python -m ingestion.transform.access_dataset 2027-01-19 [--time 12:00] [--version V]` runs
the engine over every station for six departures, five minutes apart, and writes under
`.../access/<version>/reachability/<date>/<HHMM>/`: `stations.parquet` (R, its 10th and 90th
percentile, typical reach, destination accessibility A), `places.parquet`, `hexagons_r{6,7,8}.parquet`,
`inequality.json` (Gini and Lorenz curves), `network.json` (the pair share, nationally and by canton)
and `diagnostics.json`. Only places in Switzerland are destinations. Checks that fail stop the write.
The results and their limits are in [the research note](../../../docs/research/reachability-dataset.md).

`uv run python -m ingestion.transform.export_access 2027-01-19 --out ../../web/static/data` turns it
into the files the Access page reads (`access/`: hexagons at resolutions 6 and 7, the Swiss stations,
the inequality and network files, and an index that names the engine's timetable). It needs the
release build of the engine (`cargo build --release -p access`) only for the live question
(`access serve`), which the API asks for one origin at a time.

## Temporal connectivity (`access_temporal`)

`uv run python -m ingestion.transform.access_temporal [--version V]` takes the 18 reachability
datasets of the grid (06:00, 09:00, 12:00, 18:00, 21:00 and 23:00 on 19/01/2027, 23/01/2027 and
24/01/2027; build each with `access_dataset <date> --time <HH:MM>`) and writes `.../access/<version>/temporal/`:
`grid.parquet` (R at every station, day and time), `stations.parquet` (R(60) at each cell, the evening
ratio R(21:00)/R(12:00), the early ratio R(06:00)/R(12:00), the Saturday and Sunday ratios to the
weekday at 12:00, the flag for stations under 10 places at 23:00, the last departure of the day's own
trips from the timetable, and the latest departure on a 15 minute grid, from 19:00, that still reaches
10 places in 60 minutes), `cantons.parquet` and `summary.json`. A ratio is empty for a station that
reaches fewer than 10 places at its denominator. The bundle's `trips.parquet` carries `day_shift`
(-1, 0, 1: which date a trip belongs to) for the last departures. `export_access` writes the grid's
files for the page when this folder exists.

## Frequency, modes and underserved places (`access_frequency`)

`uv run python -m ingestion.transform.access_frequency [--version V]` reads the three timetable bundles
(Tuesday 19/01/2027, Saturday 23/01/2027, Sunday 24/01/2027) and the weekday 12:00 reachability dataset, and
writes `.../access/<version>/frequency/`: `hourly.parquet` (departures per station, day, hour and mode),
`stations.parquet`, `municipalities.parquet` (departures per hour, the share by mode, bus-only and
rail-on-some-days flags, R(30/60/90) of the best-reaching station, trips to the ten hubs, the five index
components and the index), `cantons.parquet`, `hubs.json` and `summary.json`. A departure is a stop that is not a
trip's last; the rate is the average of the hours 06 to 21. The ten hubs are the ten cities with the most
weekday departures (a city is the first word of its places' names, counted once by its busiest place), since
the timetable has no population; the engine's `access hubs` command finds each station's typical trip to
them (weekday 12:00, six departures, up to four hours). The index is the mean of five percentile ranks with
equal weights, not tuned. `export_access` adds `municipalities.json` and `frequency.json` to the web data.
Run it after `access_dataset` and before `export_access`; with the engine built (`cargo build --release -p access`).

## The network without a mode (`access_modes`)

`access_dataset <date> --without bus|rail|tram|ferry|cable` builds the reachability dataset with a mode taken out
(`cable` is cable cars and funiculars), next to the baseline in `.../reachability/<date>/1200_no_<mode>/`. The five
are independent and can run side by side (about 45 s each alone, 2 min 14 s for all five, three at a time).

`uv run python -m ingestion.transform.access_modes [--version V]` then compares them with the baseline (weekday
19/01/2027, 12:00) and asks the engine what the journeys are made of (`access modes`, which rebuilds the earliest
journey to every place within 60 minutes for every station and departure, 43 million in 34 s). It writes
`.../access/<version>/modes/`: `stations.parquet` (R and typical reach with and without each mode, the share of R(60)
lost, the journeys by mode, the seconds to the nearest rail station by any mode, by bus and on foot),
`places.parquet`, `cantons.parquet`, `interchanges.parquet` and `summary.json`. It stops if a station reaches more
without a mode than with it. `export_access` adds the page's files when this folder exists. The findings are in
[the research note](../../../docs/research/mode-dependency.md).

## Closures, service cuts and lost interchanges (`access_closures`)

`uv run python -m ingestion.transform.access_closures [--version V]` runs ten closed corridors, two service cuts and the
interchanges with the highest betweenness and with the most changes, all on the weekday at 12:00. The model is in
[ADR 0025](../../../docs/architecture/adr/0025-disruption-model.md): trips are cancelled whole and nothing replaces them,
so losses are upper bounds. It writes `.../access/<version>/closures/`: a folder per scenario with `disruption.json` (what
the engine takes out), `origins.parquet` (R with and without it, and the journeys lost, diverted and later, per station),
`cantons.parquet`, `links.parquet` and `changes.parquet` (what the diverted journeys use, before and after),
`extra.parquet` (minutes added) and `summary.json`; `times/` with the first corridor at 18:00 and on a Saturday;
`alternatives.parquet` (each station without its busiest link); `stations.parquet`; and `summary.json`. It then builds the
reachability dataset of each corridor and cut in `.../reachability/<date>/1200_closed_<name>/`, which `export_access`
turns into the page's files (`--no-datasets` leaves this out). It stops if the undisturbed R(60) is not the dataset's, or
if a station reaches more with a disruption than without.
The whole run took 25 minutes and 1.2 GB on 19/01/2027, mostly on 6 cores. It uses every core it is given; limit it
with `taskset`.

One closure of your own prints its findings and leaves the rest as it is:

```bash
uv run python -m ingestion.transform.access_closures --between "Sargans" "Chur"
uv run python -m ingestion.transform.access_closures --link "Spiez" "Visp" --day saturday --time 18:00
```

The findings are in [the research note](../../../docs/research/corridor-closures.md).
