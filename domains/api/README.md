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

It reads the transformed timetables in `data/silver/static`, or `GTFS_S_SILVER_DIR`, and skips
any with another contract version. To add one, from `domains/ingestion/transform`:

```bash
uv run python -m ingestion.transform --version <snapshot>
```

## Endpoints

- `GET /api/timetables`: the publications and the dates each covers.
- `GET /api/compare?old=YYYY-MM-DD&new=YYYY-MM-DD`: the lines on each day and how they differ.
  `old_timetable` and `new_timetable` name a publication.
- `GET /api/vehicles?date=YYYY-MM-DD`: every trip on the road that day, with its times at each
  station.
