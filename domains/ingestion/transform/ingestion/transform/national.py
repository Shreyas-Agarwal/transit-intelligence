"""National Silver tables (contract 4, replaces the Zurich subset of ADR 0011).

Nothing here knows a region. `stops` is every Bronze stop and the rest is the whole feed; a city is
a view applied later. `stop_times` is not built here: it is too large to hold, so
`partitions.py` writes it a trip bucket at a time.

Heavy filters run on the untyped Bronze tables and only the small result is typed, because typing
every one of ~50M rows first costs more than 3 GB.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from .contract import typed
from .identity import StationAliases
from .ids import with_stable_key
from .modes import mode_family
from .service_calendar import build_service_days
from .source import source_id
from .stations import assign_stations
from .tables import Tables, as_lazy


def build_stops(tables: Tables, aliases: StationAliases | None = None) -> pl.DataFrame:
    """Every Bronze stop, typed, with `location_state` and the station it rolls up to. No row is
    dropped."""
    source = typed("stops", as_lazy(tables)["stops"])
    if "location_state" not in source.collect_schema().names():
        source = source.with_columns(
            pl.when(pl.col("stop_lat").is_null() | pl.col("stop_lon").is_null())
            .then(pl.lit("missing"))
            .otherwise(pl.lit("ok"))
            .alias("location_state")
        )
    return assign_stations(source.collect(engine="streaming"), aliases)


def build_routes(tables: Tables) -> pl.DataFrame:
    """Every route with its `mode` and `line_key`."""
    source = typed("routes", as_lazy(tables)["routes"])
    has_type = "route_type" in source.collect_schema().names()
    routes = source.with_columns(
        mode_family(pl.col("route_type") if has_type else pl.lit(None)).alias("mode")
    ).collect(engine="streaming")
    # A "line" outlives a timetable year: route_ids embed the year
    # (`...-j26-1` -> `...-j27-1`), but agency + public name + type don't.
    line_cols = [c for c in ("agency_id", "route_short_name", "route_type") if c in routes.columns]
    if not line_cols:
        return routes
    return with_stable_key(routes, "line_key", "line", line_cols, source_id())


SERVICE_DAYS_DIR = "service_days"
SERVICE_DAYS_PARTS = 16


def write_service_days(tables: Tables, staging: Path) -> int | None:
    """`service_days/part=NN.parquet`: `(service_id, date)` for every date any service runs.

    Expanding every service of the country into one frame needs more than 3 GB, so the services
    are taken in `SERVICE_DAYS_PARTS` groups and each group is written on its own; a service is
    in exactly one part. Returns the row count, or None when the feed has no calendar at all."""
    lazy = as_lazy(tables)
    calendar = typed("calendar", lazy["calendar"]) if "calendar" in lazy else None
    exceptions = (
        typed("calendar_dates", lazy["calendar_dates"]) if "calendar_dates" in lazy else None
    )
    sources = [
        frame.select("service_id")
        for frame in (calendar, exceptions)
        if frame is not None and "service_id" in frame.collect_schema().names()
    ]
    if not sources:
        return None
    services = (
        pl.concat(sources).drop_nulls().unique().sort("service_id").collect(engine="streaming")
    )
    out = staging / SERVICE_DAYS_DIR
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    size = max(1, -(-services.height // SERVICE_DAYS_PARTS))
    for part in range(SERVICE_DAYS_PARTS):
        chunk = services.slice(part * size, size)
        if chunk.is_empty():
            break
        days = build_service_days(calendar, exceptions, chunk)
        if days is not None:
            days.write_parquet(out / f"part={part:02d}.parquet")
            total += days.height
    return total
