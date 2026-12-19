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
- `GET /api/cities`: the city ids, each with the timetables that have a view of it.
- `GET /api/compare?city=<id>&old=YYYY-MM-DD&new=YYYY-MM-DD`: the city's lines on each day and how
  they differ. `old_timetable` and `new_timetable` name a publication.
- `GET /api/vehicles?city=<id>&date=YYYY-MM-DD`: every trip of the city on the road that day, with
  its times at each station.

## Published data

The public site has no API: it reads a set of this API's responses written to files
([ADR 0020](../../docs/architecture/adr/0020-static-published-dataset.md)). From the repository
root:

```bash
mise run publish:data
```

[published.config.json](../web/published.config.json) names the `city` and lists the dates and comparison pairs. A pair
may name a publication on either side with `old_timetable` and `new_timetable`. Dates and pairs may
carry labels for the site, which opens on the first pair. The output goes to
`domains/web/static/data/published`, which is not committed:

- `run/<date>.json`: the body of `/api/vehicles`.
- `compare/<old>__<new>.json`: the body of `/api/compare`; a named publication follows its date
  after `@`.
- `index.json`: the format number, what was published, and each file's size and SHA-256.

The command prints every file's size and writes nothing above 70 MB in total (`--max-mb`).
