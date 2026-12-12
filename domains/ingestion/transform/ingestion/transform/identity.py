"""Identity resolution (ADR 0016 section 5).

A derived key is only as durable as the natural key behind it. When a station is
renumbered or two are merged, a person records it in `identity_aliases.csv`
(`external id -> canonical id`) and the station keeps the identity we first knew
it by. Every snapshot also writes an `identity_map`, so the history of which
external identifiers meant which internal entity can be queried.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import polars as pl

ALIAS_COLUMNS = (
    "entity_type",
    "external_scheme",
    "external_id",
    "canonical_id",
    "reason",
    "first_snapshot",
)
SCHEMES = ("didok", "parent_station", "stop_id")

# (external_scheme, external_id) -> canonical station id
StationAliases = dict[tuple[str, str], str]


def aliases_path() -> Path:
    override = os.environ.get("GTFS_S_IDENTITY_ALIASES")
    return Path(override) if override else Path(__file__).parents[2] / "identity_aliases.csv"


def load_station_aliases(snapshot_version: str, path: Path | None = None) -> StationAliases:
    """The station aliases in force for `snapshot_version`."""
    source = path or aliases_path()
    if not source.exists():
        return {}
    with source.open(newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != ALIAS_COLUMNS:
            raise ValueError(f"{source}: expected columns {ALIAS_COLUMNS}")
        rows = list(reader)

    aliases: StationAliases = {}
    for row in rows:
        if row["entity_type"] != "station" or row["external_scheme"] not in SCHEMES:
            raise ValueError(f"{source}: unsupported alias {row}")
        key = (row["external_scheme"], row["external_id"])
        if key in aliases:
            raise ValueError(f"{source}: {key} is aliased twice")
        if snapshot_version >= row["first_snapshot"]:
            aliases[key] = row["canonical_id"]

    # One hop only: a chain would make the result depend on the order applied.
    chained = sorted(set(aliases.values()) & {external for _, external in aliases})
    if chained:
        raise ValueError(f"{source}: alias chain through {chained}; point at the final id")
    return aliases


def build_identity_map(stops: pl.DataFrame, routes: pl.DataFrame) -> pl.DataFrame:
    """`(entity_type, external_scheme, external_id, canonical_id, internal_key)`
    for every station in the feed and every line of the region."""
    stations = stops.select(
        pl.lit("station").alias("entity_type"),
        pl.col("station_id_basis").cast(pl.String).alias("external_scheme"),
        pl.col("source_station_id").alias("external_id"),
        pl.col("station_id").alias("canonical_id"),
        pl.col("station_key").alias("internal_key"),
    ).unique()
    if "line_key" not in routes.columns:
        return stations.sort("entity_type", "external_scheme", "external_id")

    parts = [c for c in ("agency_id", "route_short_name", "route_type") if c in routes.columns]
    lines = routes.select(
        pl.lit("line").alias("entity_type"),
        pl.lit("route_id").alias("external_scheme"),
        pl.col("route_id").alias("external_id"),
        pl.concat_str(
            [pl.col(c).cast(pl.String).fill_null("") for c in parts], separator="|"
        ).alias("canonical_id"),
        pl.col("line_key").alias("internal_key"),
    ).unique()
    return pl.concat([stations, lines]).sort("entity_type", "external_scheme", "external_id")
