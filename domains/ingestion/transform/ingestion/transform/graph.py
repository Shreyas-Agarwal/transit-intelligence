"""Canonical transit graph (v1) — the first graph representation of the
network, established as a stable base to inspect and validate before station
collapsing, transfer modelling, temporal edge weights, or route-level
abstractions land on top of it.

The model:

* One **node** per non-`external` stop. Node source is the Silver `stops`
  artifact (`subset.py`'s `stop_type` classification): `internal` and
  `boundary` stops are materialized as nodes, `external` stops never appear.
* One **directed edge** per `(source_stop_id, target_stop_id)` pair observed
  as a consecutive `stop_sequence` traversal within any GTFS trip — trip
  order is authoritative, nothing is inferred from geometry or distance.
  Edges are aggregated across every trip/route that makes that exact
  traversal (`route_count`, `trip_count`); A -> B and B -> A are independent
  edges, never collapsed into one.
* **Bounded**: an edge is kept only when both its source and target are
  non-external. A trip segment that touches an `external` stop on either end
  is dropped, which is what keeps `external` stops out of the graph even
  though edges are derived from the full nationwide `trips` / `stop_times`
  (not the Zurich-only `internal_trips` subset `subset.py` builds) — using
  the full trip universe here, rather than the already-filtered one, is what
  makes multi-entry/exit trips and boundary-to-boundary traversals (via a
  trip that never itself touches an `internal` stop) come out correctly.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from .tables import Tables, as_lazy

# Memory/time trade-off for edge construction. Sorting all ~50M nationwide
# `stop_times` rows at once needs ~7-8 GB; 16 buckets of ~1/16th of the trips
# peak at ~3 GB at the cost of re-scanning the Parquet once per bucket
# (measured on the 2026-12 feed: ~13 s total vs ~10 s one-shot). More buckets
# barely help below this; the floor is the `trips` table and scan overhead.
N_BUCKETS = 16

NODE_COLUMNS = ("stop_id", "stop_name", "stop_lat", "stop_lon", "stop_type")


@dataclass
class TransitGraph:
    nodes: pl.DataFrame
    edges: pl.DataFrame


def _build_nodes(stops: pl.DataFrame) -> pl.DataFrame:
    return stops.filter(pl.col("stop_type") != "external").select(list(NODE_COLUMNS))


def _bucket_edges(
    stop_times: pl.LazyFrame,
    trips: pl.LazyFrame,
    node_ids: pl.DataFrame,
    bucket: int,
) -> pl.DataFrame:
    """Edges contributed by the trips hashing into `bucket`.

    Returns one row per `(source, target)` with that bucket's `trip_count` and
    the *set* of routes seen — route sets, not counts, because a route's trips
    spread over several buckets and a count can't be merged without
    double-counting.
    """
    in_bucket = pl.col("trip_id").hash() % N_BUCKETS == bucket

    consecutive_pairs = (
        stop_times.select("trip_id", "stop_id", pl.col("stop_sequence").cast(pl.Int64))
        .filter(in_bucket)
        .sort(["trip_id", "stop_sequence"])
        .with_columns(pl.col("stop_id").shift(-1).over("trip_id").alias("target_stop_id"))
        .rename({"stop_id": "source_stop_id"})
        .drop_nulls("target_stop_id")  # trip's last stop has no successor
        .select("trip_id", "source_stop_id", "target_stop_id")
    )

    bounded_pairs = consecutive_pairs.join(
        node_ids.lazy().rename({"stop_id": "source_stop_id"}), on="source_stop_id", how="semi"
    ).join(node_ids.lazy().rename({"stop_id": "target_stop_id"}), on="target_stop_id", how="semi")

    return (
        bounded_pairs.join(trips.filter(in_bucket), on="trip_id", how="left")
        .group_by(["source_stop_id", "target_stop_id"])
        .agg(
            pl.col("route_id").unique().alias("routes"),
            pl.col("trip_id").n_unique().alias("trip_count"),
        )
        .collect(engine="streaming")
    )


def _build_edges(tables: dict[str, pl.LazyFrame], node_ids: pl.DataFrame) -> pl.DataFrame:
    """Edges are built one `trip_id` hash bucket at a time. A trip's rows all
    hash to the same bucket, so consecutive-stop pairing is exact within a
    bucket, and peak memory is ~1/`N_BUCKETS` of sorting the whole ~50M-row
    nationwide `stop_times` at once (see `N_BUCKETS`)."""
    trips = tables["trips"].select("trip_id", "route_id")

    parts = [
        _bucket_edges(tables["stop_times"], trips, node_ids, bucket)
        for bucket in range(N_BUCKETS)
    ]

    # A trip lives in exactly one bucket, so trip counts add exactly; routes
    # are unioned across buckets before counting.
    merged = pl.concat(parts)
    keys = ["source_stop_id", "target_stop_id"]

    trip_counts = merged.group_by(keys).agg(pl.col("trip_count").sum().cast(pl.UInt32))
    route_counts = (
        merged.select(*keys, "routes")
        .explode("routes", empty_as_null=False)
        .group_by(keys)
        .agg(pl.col("routes").n_unique().cast(pl.UInt32).alias("route_count"))
    )
    return (
        route_counts.join(trip_counts, on=keys)
        .select(*keys, "route_count", "trip_count")
        .sort(keys)
    )


def build_transit_graph(tables: Tables, stops: pl.DataFrame) -> TransitGraph:
    """`tables` is the full Bronze snapshot (as loaded by
    `pipeline._load_tables`) and `stops` is the same snapshot's already
    `stop_type`-classified Silver `stops` artifact (`subset.py`).
    """
    nodes = _build_nodes(stops)
    edges = _build_edges(as_lazy(tables), nodes.select("stop_id"))
    return TransitGraph(nodes=nodes, edges=edges)
