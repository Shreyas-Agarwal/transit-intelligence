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
`station_id_basis` records which of the three was used, and a recorded alias
(`identity.py`) maps a renumbered or merged station back to its earlier id.

`station_key` / `stop_key` are the derived 53-bit keys (`ids.py`).
"""

from __future__ import annotations

import polars as pl

from .contract import clean
from .identity import StationAliases
from .ids import with_stable_key
from .source import source_id

_SCOPE_RANK = {"unknown": 0, "outside": 1, "inside": 2}
_RELATION_RANK = {"external": 0, "boundary": 1, "internal": 2}


def assign_stations(stops: pl.DataFrame, aliases: StationAliases | None = None) -> pl.DataFrame:
    """Adds `source_station_id`, `station_id_basis`, `station_id`, `station_key`
    and `stop_key`. Idempotent."""
    if "station_id" in stops.columns and "stop_key" in stops.columns:
        return stops

    none = pl.repeat(None, pl.len(), dtype=pl.String)
    didok = clean("didok") if "didok" in stops.columns else none
    parent = clean("parent_station") if "parent_station" in stops.columns else none
    # A parent that doesn't exist identifies nothing.
    parent = pl.when(parent.is_in(stops["stop_id"].implode())).then(parent)

    out = stops.with_columns(
        pl.coalesce(didok, parent, pl.col("stop_id")).cast(pl.String).alias("source_station_id"),
        pl.when(didok.is_not_null())
        .then(pl.lit("didok"))
        .when(parent.is_not_null())
        .then(pl.lit("parent_station"))
        .otherwise(pl.lit("stop_id"))
        .alias("station_id_basis"),
    )
    station_id = pl.col("source_station_id")
    for (scheme, external), canonical in (aliases or {}).items():
        station_id = (
            pl.when(
                (pl.col("station_id_basis") == scheme) & (pl.col("source_station_id") == external)
            )
            .then(pl.lit(canonical))
            .otherwise(station_id)
        )
    out = out.with_columns(station_id.alias("station_id"))
    out = with_stable_key(out, "stop_key", "stop", ["stop_id"], source_id())
    return with_stable_key(out, "station_key", "station", ["station_id"], source_id())


def build_stations(stops: pl.DataFrame) -> pl.DataFrame:
    """One row per station: name and position from its `location_type = 1`
    parent when it has a location (else its first located platform),
    `geographic_scope` / `network_relation` the strongest of any member
    (inside > outside > unknown; internal > boundary > external), and `n_stops`
    the number of platforms/bays rolled up."""
    stops = assign_stations(stops)
    is_parent = (
        (pl.col("location_type") == 1) if "location_type" in stops.columns else pl.lit(False)
    )
    ranked = stops.with_columns(
        is_parent.alias("_is_parent"), pl.col("stop_lat").is_not_null().alias("_located")
    ).sort(["_located", "_is_parent", "stop_id"], descending=[True, True, False])
    aggs = [
        pl.col("station_key").first(),
        pl.col("station_id_basis").first(),
        pl.col("stop_name").first().alias("station_name"),
        pl.col("stop_lat").first().alias("station_lat"),
        pl.col("stop_lon").first().alias("station_lon"),
        (~pl.col("_is_parent")).sum().cast(pl.UInt32).alias("n_stops"),
    ]
    ranks = {
        name: rank
        for name, rank in (
            ("geographic_scope", _SCOPE_RANK),
            ("network_relation", _RELATION_RANK),
        )
        if name in stops.columns
    }
    aggs += [
        pl.col(name).replace_strict(rank, return_dtype=pl.Int8).max().alias(name)
        for name, rank in ranks.items()
    ]

    stations = ranked.group_by("station_id", maintain_order=True).agg(aggs)
    stations = stations.with_columns(
        pl.col(name).replace_strict({v: k for k, v in rank.items()}, return_dtype=pl.String)
        for name, rank in ranks.items()
    )
    return stations.sort("station_id")
