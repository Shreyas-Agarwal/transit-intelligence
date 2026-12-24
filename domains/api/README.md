# api

The HTTP API: what changed between two service days
([ADR 0019](../../docs/architecture/adr/0019-comparison-api.md)), and a day's trips to animate.

## Run it

From the repository root, with the toolchain from `mise.toml`:

```bash
mise dev   # the site on http://localhost:5173 and this API on :8000
```

Alone: `make dev` here, then <http://127.0.0.1:8000/docs> for the schema. `make ci` is what CI runs.

## Data

It reads the contract 4 timetables in `data/silver/<source_id>/static`, or `GTFS_S_SILVER_DIR`, and
skips any with another contract version. A city's inside stations come from its view in
`data/silver/<source_id>/city`, or `GTFS_S_SILVER_CITY_DIR`; build one with
`uv run python -m ingestion.transform.city_view <city>`. To add one, from `domains/ingestion/transform`:

```bash
uv run python -m ingestion.transform --version <snapshot>
```

## Endpoints

- `GET /api/timetables`: the publications and the dates each covers.
- `GET /api/cities`: the city ids, each with the timetables that have a view of it, and, where
  its map files were exported, its name and the box its map opens on.
- `GET /api/cities/<id>/files/<name>`: one of the files `export_web` wrote for a city (nodes,
  edges, weights, walks, contexts, cuts, the delay files, `meta.json`); nothing else is served.
  They are read from `domains/web/static/data`, or `GTFS_S_WEB_DATA_DIR`.
- `GET /api/compare?city=<id>&old=YYYY-MM-DD&new=YYYY-MM-DD`: the city's lines on each day and how
  they differ. `old_timetable` and `new_timetable` name a publication.
- `GET /api/network?city=<id>&date=YYYY-MM-DD`: the trips on each link of the city's network that
  day, by station keys and mode: what the Network page draws when a date is picked.
- `GET /api/vehicles?city=<id>&date=YYYY-MM-DD`: every trip of the city on the road that day, with
  its times at each station.
- `GET /api/access/<file>`: one of the files `export_access` wrote (`index.json`, `stations.json`,
  `hexagons_r6.json`, `hexagons_r7.json`, `inequality.json`, `network.json`, `figures.json`,
  `temporal.json`, `temporal_stations.json`, `municipalities.json`, `frequency.json`, `modes.json`,
  `modes_stations.json`, `closures.json`, `closures_stations.json`, and `cells_r<6|7>_<day>_<HHMM>.json`,
  `cells_r<6|7>_no_<mode>.json` and `cells_r<6|7>_closed_<name>.json`, the values of every hexagon for one day and time of
  the grid, or at the baseline without one mode or with one corridor closed); nothing else is served. Read from `<web data>/access`.
- `GET /api/access/origin?station=<idx>[&day=weekday|saturday|sunday][&time=HH:MM][&without=bus|rail|tram|ferry|cable][&closed=<name>]`: the places reached
  from one station within 90 minutes, with the minutes each took, for one departure of the grid (the
  baseline when none is named; another day or time is 422). `without` takes a mode out, at the baseline
  day and time only (elsewhere it is 422). `closed` closes a corridor or cuts a service listed in `index.json`,
  also at the baseline only, and not together with `without`. Each day has its own engine process, and one more
  serves the closure asked for last. It asks `access serve`, the Rust routing
  engine, which the API starts on the first question and keeps; a station takes a few milliseconds
  once it is running (about 0.3 s for the first, which loads the timetable). The engine is found at
  `domains/ingestion/extract/target/release/access`, or `ACCESS_BIN`; without it the answer is 503.
  The published site has no API, so the Access page is not part of it yet.

## Published data

The public site has no API: it reads a set of this API's responses written to files
([ADR 0020](../../docs/architecture/adr/0020-static-published-dataset.md)). From the repository
root:

```bash
mise run publish:data
```

[published.config.json](../web/published.config.json) names the `cities`, which share the dates and comparison pairs. A pair
may name a publication on either side with `old_timetable` and `new_timetable`. Dates and pairs may
carry labels for the site, which opens on the first pair. The output goes to
`domains/web/static/data/published`, which is not committed:

- `<city>/run/<date>.json`: the body of `/api/vehicles`.
- `<city>/compare/<old>__<new>.json`: the body of `/api/compare`; a named publication follows its
  date after `@`.
- `index.json`: the format number, what was published for each city, and each file's size and
  SHA-256.

The command prints every file's size and writes nothing above 70 MB in total (`--max-mb`).
