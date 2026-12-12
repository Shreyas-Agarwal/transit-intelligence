"""Platform -> station roll-up (ADR 0015).

The feed models a station as a `location_type = 1` parent row plus one child
stop per platform/bay, and every row carries the Swiss `didok` station number.
The map and the network want one dot per station, not one per platform, so a
stop's `station_id` is:

    coalesce(didok, parent_station, stop_id)

`didok` is the stable, human-meaningful station identity (it survives feed
versions and is what Swiss operators themselves use). The two fallbacks mean a
feed without `didok`, or a stray stop with no parent, still gets a usable
station rather than an error — a standalone stop simply is its own station.

`station_key` / `stop_key` are the derived 53-bit keys (`ids.py`).
"""

from __future__ import annotations

import polars as pl

from .ids import with_stable_key

_TYPE_RANK = {"external": 0, "boundary": 1, "internal": 2}


def assign_stations(stops: pl.DataFrame) -> pl.DataFrame:
    """Adds `station_id`, `station_key` and `stop_key`. Idempotent."""
    if "station_id" in stops.columns and "stop_key" in stops.columns:
        return stops

    candidates = [pl.col(c) for c in ("didok", "parent_station") if c in stops.columns]
    out = stops.with_columns(
        pl.coalesce(*candidates, pl.col("stop_id")).cast(pl.String).alias("station_id")
    )
    out = with_stable_key(out, "stop_key", "stop", ["stop_id"])
    return with_stable_key(out, "station_key", "station", ["station_id"])


def build_stations(stops: pl.DataFrame) -> pl.DataFrame:
    """One row per station: name and position from its `location_type = 1`
    parent when present (else its first platform), `station_type` the strongest
    classification of any member (internal > boundary > external), and
    `n_stops` the number of platforms/bays rolled up."""
    stops = assign_stations(stops)
    is_parent = (
        (pl.col("location_type") == 1) if "location_type" in stops.columns else pl.lit(False)
    )
    has_type = "stop_type" in stops.columns

    ranked = stops.with_columns(is_parent.alias("_is_parent")).sort(
        ["_is_parent", "stop_id"], descending=[True, False]
    )
    aggs = [
        pl.col("station_key").first(),
        pl.col("stop_name").first().alias("station_name"),
        pl.col("stop_lat").first().alias("station_lat"),
        pl.col("stop_lon").first().alias("station_lon"),
        (~pl.col("_is_parent")).sum().cast(pl.UInt32).alias("n_stops"),
    ]
    if has_type:
        rank = pl.col("stop_type").replace_strict(_TYPE_RANK, default=0, return_dtype=pl.Int8)
        aggs.append(rank.max().alias("_rank"))

    stations = ranked.group_by("station_id", maintain_order=True).agg(aggs)
    if has_type:
        inverse = {v: k for k, v in _TYPE_RANK.items()}
        stations = stations.with_columns(
            pl.col("_rank")
            .replace_strict(inverse, default="external", return_dtype=pl.String)
            .alias("station_type")
        ).drop("_rank")
    return stations.sort("station_id")
