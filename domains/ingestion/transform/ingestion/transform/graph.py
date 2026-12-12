"""Canonical transit network (ADR 0015).

The model, at **station** grain (platforms rolled up via `stations.py`):

* **Nodes** — one per non-`external` station (`internal` = inside the region
  boundary, `boundary` = touched by a trip that also touches the region).
* **Edges** — one directed edge per `(source_station, target_station, mode)`,
  derived from consecutive `stop_sequence` pairs of every trip in the feed.
  Trip order is authoritative; nothing is inferred from geometry. A hop whose
  two ends are the same station (a platform change within one station) is not
  an edge. A hop with an `external` end is dropped, which keeps `external`
  stations out of the graph even though edges come from the full nationwide
  `stop_times`.
* **Edge weights** — `edge_weights`: average trips per day for each
  `(edge, weekday, time band)` over the feed's service calendar
  (`service_calendar.py`), plus `implied_average_headway_min`
  (band length over trips per day: service intensity, not departure intervals).
  Edges themselves carry
  feed-wide counts, mean scheduled runtime and great-circle distance.
* **Transfers** — `transfer_edges`: walking links between *different* stations
  from the feed's `transfers` table, with their minimum transfer time.
* **Analytics** — `node_metrics` and `busiest_corridors` (`analytics.py`).

Memory: trips are processed in `N_BUCKETS` hash buckets of `trip_id` (a trip's
rows all land in one bucket, so consecutive-stop pairing is exact). Sorting the
whole ~50M-row nationwide `stop_times` at once needs ~7-8 GB; per bucket the
peak stays inside ~3 GB, at the cost of re-scanning the Parquet once per bucket.

Tolerance: a trip whose stop order can't be trusted (an unusable
`stop_sequence`, or one sequence number naming two different stops) contributes
no edges, because pairing its remaining rows would invent links. Repeated rows
for the same stop are de-duplicated and negative runtimes are nulled. All of
these are counted in `TransitGraph.diagnostics` rather than failing the run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import polars as pl

from .analytics import compute_analytics
from .contract import typed
from .ids import with_stable_key
from .modes import mode_family
from .service_calendar import weekday_date_counts
from .stations import assign_stations, build_stations
from .tables import Tables

N_BUCKETS = 32

# (name, first hour inclusive, last hour exclusive) of the *source* departure,
# on the 24h clock — service-day hours >= 24 wrap into `night`.
BANDS: tuple[tuple[str, int, int], ...] = (
    ("night", 0, 6),
    ("am_peak", 6, 9),
    ("midday", 9, 16),
    ("pm_peak", 16, 19),
    ("evening", 19, 24),
)
BAND_MINUTES = {name: (end - start) * 60 for name, start, end in BANDS}

NODE_COLUMNS = (
    "station_id",
    "station_key",
    "station_name",
    "station_lat",
    "station_lon",
    "station_type",
    "n_stops",
)
_EARTH_RADIUS_M = 6_371_008.8


@dataclass
class TransitGraph:
    nodes: pl.DataFrame
    edges: pl.DataFrame
    edge_weights: pl.DataFrame
    transfer_edges: pl.DataFrame
    node_metrics: pl.DataFrame
    busiest_corridors: pl.DataFrame
    diagnostics: dict[str, int] = field(default_factory=dict)

    def artifacts(self) -> dict[str, pl.DataFrame]:
        return {
            "nodes": self.nodes,
            "edges": self.edges,
            "edge_weights": self.edge_weights,
            "transfer_edges": self.transfer_edges,
            "node_metrics": self.node_metrics,
            "busiest_corridors": self.busiest_corridors,
        }


def _band(departure_secs: pl.Expr) -> pl.Expr:
    hour = (departure_secs // 3600) % 24
    expr = pl.when(departure_secs.is_null()).then(None)
    for name, _start, end in BANDS[:-1]:
        expr = expr.when(hour < end).then(pl.lit(name))
    return expr.otherwise(pl.lit(BANDS[-1][0]))


def _haversine_m(lat1: pl.Expr, lon1: pl.Expr, lat2: pl.Expr, lon2: pl.Expr) -> pl.Expr:
    rad = math.pi / 180.0
    dphi = (lat2 - lat1) * rad
    dlam = (lon2 - lon1) * rad
    a = (dphi / 2).sin() ** 2 + (lat1 * rad).cos() * (lat2 * rad).cos() * (dlam / 2).sin() ** 2
    return 2 * _EARTH_RADIUS_M * a.sqrt().arcsin()


def _ensure(lf: pl.LazyFrame, columns: dict[str, pl.DataType]) -> pl.LazyFrame:
    present = set(lf.collect_schema().names())
    missing = [pl.lit(None, dtype=t).alias(c) for c, t in columns.items() if c not in present]
    return lf.with_columns(missing) if missing else lf


def _scan_bucket(
    lf: pl.LazyFrame, bucket: int, columns: list[str | pl.Expr] | None = None
) -> pl.DataFrame:
    out = lf.filter(pl.col("trip_id").hash() % N_BUCKETS == bucket)
    if columns:
        out = out.select(columns)
    return out.collect(engine="streaming")


def _typed_stop_times(raw_rows: pl.DataFrame) -> pl.DataFrame:
    """Types one bucket's raw rows and guarantees the columns the graph reads.
    Every row is kept, an unusable `stop_sequence` as null, so the caller can
    see which trips have a hole in their stop order."""
    rows = typed("stop_times", raw_rows.lazy(), drop_invalid=False).collect()
    missing = [
        pl.lit(None, dtype=pl.Int32).alias(c)
        for c in ("arrival_secs", "departure_secs")
        if c not in rows.columns
    ]
    return rows.with_columns(missing).select(
        "trip_id",
        "stop_id",
        pl.col("stop_sequence").cast(pl.Int32),
        "arrival_secs",
        "departure_secs",
    )


def _empty_weights() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "edge_key": pl.Int64,
            "dow": pl.Int8,
            "band": pl.String,
            "trips_per_day": pl.Float64,
            "implied_average_headway_min": pl.Float64,
        }
    )


def _build_edges_and_weights(
    tables: dict[str, pl.LazyFrame],
    stop_station: pl.DataFrame,
    diagnostics: dict[str, int],
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`(edges, trip_weights)`: edges at `(source, target, mode)` grain with
    feed-wide counts, and per-`(edge, service_id, band)` trip counts that
    `_edge_weights` turns into trips-per-day once the calendar is known."""
    # Raw (untyped) stop_times: each bucket is filtered first and only then
    # typed — parsing times for all ~50M rows up front costs >3 GB.
    stop_times_raw = tables["stop_times"]
    wanted = ("trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time",
              "arrival_secs", "departure_secs")  # fmt: skip
    present = set(stop_times_raw.collect_schema().names())
    stop_times_raw = stop_times_raw.select([c for c in wanted if c in present])
    trips = _ensure(tables["trips"], {"route_id": pl.String(), "service_id": pl.String()}).select(
        "trip_id", "route_id", "service_id"
    )

    routes_lf = tables.get("routes")
    if routes_lf is not None and "mode" in routes_lf.collect_schema().names():
        routes = _ensure(routes_lf, {"line_key": pl.Int64()}).select("route_id", "mode", "line_key")
    elif routes_lf is not None:
        names = routes_lf.collect_schema().names()
        mode = mode_family(pl.col("route_type") if "route_type" in names else pl.lit(None))
        routes = routes_lf.select(
            "route_id", mode.alias("mode"), pl.lit(None, pl.Int64).alias("line_key")
        )
    else:
        routes = pl.LazyFrame(
            schema={"route_id": pl.String, "mode": pl.String, "line_key": pl.Int64}
        )
    routes_df = routes.collect()

    src_map = stop_station.rename({"station_id": "source_station_id"})
    tgt_map = stop_station.rename({"stop_id": "target_stop_id", "station_id": "target_station_id"})

    edge_parts: list[pl.DataFrame] = []
    weight_parts: list[pl.DataFrame] = []
    keys = ["source_station_id", "target_station_id", "mode"]

    for bucket in range(N_BUCKETS):
        rows = _typed_stop_times(_scan_bucket(stop_times_raw, bucket))
        conflicting = (pl.col("stop_id").n_unique().over("trip_id", "stop_sequence") > 1) | pl.col(
            "stop_sequence"
        ).is_null()
        broken = rows.filter(conflicting).select("trip_id").unique()
        diagnostics["broken_sequence_trips"] += broken.height
        ordered = rows.join(broken, on="trip_id", how="anti").sort(
            ["trip_id", "stop_sequence"], maintain_order=True
        )
        deduped = ordered.unique(
            subset=["trip_id", "stop_sequence"], keep="first", maintain_order=True
        )
        diagnostics["duplicate_stop_time_rows"] += ordered.height - deduped.height

        hops = (
            deduped.with_columns(
                pl.col("stop_id").shift(-1).over("trip_id").alias("target_stop_id"),
                pl.col("arrival_secs").shift(-1).over("trip_id").alias("target_arrival_secs"),
            )
            .drop_nulls("target_stop_id")
            .join(src_map, on="stop_id", how="inner")
            .join(tgt_map, on="target_stop_id", how="inner")
        )
        diagnostics["hops_considered"] += hops.height
        same_station = hops["source_station_id"] == hops["target_station_id"]
        diagnostics["intra_station_hops"] += int(same_station.sum())
        hops = hops.filter(~same_station)

        joined = (
            hops.join(_scan_bucket(trips, bucket), on="trip_id", how="left")
            .join(routes_df, on="route_id", how="left")
            .with_columns(
                pl.col("mode").fill_null("other"),
                (pl.col("target_arrival_secs") - pl.col("departure_secs")).alias("_runtime"),
            )
        )
        negative = (pl.col("_runtime") < 0).fill_null(False)
        diagnostics["negative_runtime_hops"] += int(joined.select(negative.sum()).item())
        joined = joined.with_columns(
            pl.when(negative).then(None).otherwise(pl.col("_runtime")).alias("_runtime"),
            _band(pl.col("departure_secs")).alias("_band"),
        )

        edge_parts.append(
            joined.group_by(keys).agg(
                pl.col("trip_id").n_unique().alias("trip_count"),
                pl.col("route_id").drop_nulls().unique().alias("routes"),
                pl.col("line_key").drop_nulls().unique().alias("lines"),
                pl.col("_runtime").sum().alias("runtime_sum"),
                pl.col("_runtime").count().alias("runtime_n"),
            )
        )
        weight_parts.append(
            joined.filter(pl.col("_band").is_not_null() & pl.col("service_id").is_not_null())
            .group_by([*keys, "service_id", "_band"])
            .agg(pl.col("trip_id").n_unique().alias("trips"))
            .rename({"_band": "band"})
        )

    merged = pl.concat(edge_parts)
    totals = merged.group_by(keys).agg(
        pl.col("trip_count").sum().cast(pl.UInt32),
        pl.col("runtime_sum").sum(),
        pl.col("runtime_n").sum(),
    )

    def distinct_count(column: str, alias: str) -> pl.DataFrame:
        return (
            merged.select(*keys, column)
            .explode(column, empty_as_null=False)
            .drop_nulls(column)
            .group_by(keys)
            .agg(pl.col(column).n_unique().cast(pl.UInt32).alias(alias))
        )

    edges = (
        totals.join(distinct_count("routes", "route_count"), on=keys, how="left")
        .join(distinct_count("lines", "line_count"), on=keys, how="left")
        .with_columns(
            pl.col("route_count").fill_null(0),
            pl.col("line_count").fill_null(0),
            pl.when(pl.col("runtime_n") > 0)
            .then(pl.col("runtime_sum") / pl.col("runtime_n"))
            .otherwise(None)
            .alias("mean_runtime_s"),
        )
        .drop("runtime_sum", "runtime_n")
        .sort(keys)
    )
    edges = with_stable_key(edges, "edge_key", "edge", keys)

    trip_weights = (
        pl.concat(weight_parts)
        .group_by([*keys, "service_id", "band"])
        .agg(pl.col("trips").sum())
        .join(edges.select(*keys, "edge_key"), on=keys, how="inner")
        .select("edge_key", "service_id", "band", "trips")
    )
    return edges, trip_weights


def _edge_weights(trip_weights: pl.DataFrame, service_days: pl.DataFrame | None) -> pl.DataFrame:
    """Average trips per day for each `(edge, ISO weekday, band)`: the sum over
    services of `trips x (dates that service runs on that weekday)`, divided by
    the number of distinct dates of that weekday with any service."""
    if service_days is None or service_days.is_empty() or trip_weights.is_empty():
        return _empty_weights()

    per_service, per_weekday = weekday_date_counts(service_days)
    return (
        trip_weights.lazy()
        .join(per_service.lazy(), on="service_id", how="inner")
        .group_by("edge_key", "dow", "band")
        .agg((pl.col("trips").cast(pl.Float64) * pl.col("n_dates")).sum().alias("_weighted"))
        .join(per_weekday.lazy(), on="dow", how="inner")
        .with_columns((pl.col("_weighted") / pl.col("n_total")).alias("trips_per_day"))
        .with_columns(
            (
                pl.col("band").replace_strict(BAND_MINUTES, return_dtype=pl.Int32)
                / pl.col("trips_per_day")
            ).alias("implied_average_headway_min")
        )
        .select("edge_key", "dow", "band", "trips_per_day", "implied_average_headway_min")
        .sort("edge_key", "dow", "band")
        .collect(engine="streaming")
    )


def _transfer_edges(
    transfers: pl.LazyFrame | None, stop_station: pl.DataFrame, nodes: pl.DataFrame
) -> pl.DataFrame:
    schema = {
        "source_station_id": pl.String,
        "target_station_id": pl.String,
        "source_station_key": pl.Int64,
        "target_station_key": pl.Int64,
        "min_transfer_time_s": pl.Int32,
        "distance_m": pl.Float64,
    }
    if transfers is None:
        return pl.DataFrame(schema=schema)

    lf = _ensure(
        transfers,
        {
            "transfer_type": pl.Int8(),
            "min_transfer_time": pl.Int32(),
            "from_trip_id": pl.String(),
            "to_trip_id": pl.String(),
            "from_route_id": pl.String(),
            "to_route_id": pl.String(),
        },
    )
    # Stop-to-stop walking links only: route/trip-specific rules are not edges,
    # and type 3 means "transfer not possible".
    pairs = (
        lf.filter(
            pl.col("from_trip_id").is_null()
            & pl.col("to_trip_id").is_null()
            & pl.col("from_route_id").is_null()
            & pl.col("to_route_id").is_null()
            & (pl.col("transfer_type").is_null() | pl.col("transfer_type").is_in([0, 1, 2]))
        )
        .select("from_stop_id", "to_stop_id", "min_transfer_time")
        .collect(engine="streaming")
    )
    coords = nodes.select("station_id", "station_key", "station_lat", "station_lon")
    return (
        pairs.join(
            stop_station.rename({"stop_id": "from_stop_id", "station_id": "source_station_id"}),
            on="from_stop_id",
        )
        .join(
            stop_station.rename({"stop_id": "to_stop_id", "station_id": "target_station_id"}),
            on="to_stop_id",
        )
        .filter(pl.col("source_station_id") != pl.col("target_station_id"))
        .group_by("source_station_id", "target_station_id")
        .agg(pl.col("min_transfer_time").min().cast(pl.Int32).alias("min_transfer_time_s"))
        .join(
            coords.rename(
                {
                    "station_id": "source_station_id",
                    "station_key": "source_station_key",
                    "station_lat": "_lat1",
                    "station_lon": "_lon1",
                }
            ),
            on="source_station_id",
        )
        .join(
            coords.rename(
                {
                    "station_id": "target_station_id",
                    "station_key": "target_station_key",
                    "station_lat": "_lat2",
                    "station_lon": "_lon2",
                }
            ),
            on="target_station_id",
        )
        .with_columns(
            _haversine_m(pl.col("_lat1"), pl.col("_lon1"), pl.col("_lat2"), pl.col("_lon2")).alias(
                "distance_m"
            )
        )
        .select(list(schema))
        .sort("source_station_id", "target_station_id")
    )


def build_transit_graph(
    tables: Tables,
    stops: pl.DataFrame,
    service_days: pl.DataFrame | None = None,
) -> TransitGraph:
    """`tables` is the full Bronze snapshot (lazy, as loaded by
    `pipeline._load_tables`, or eager frames in tests); `stops` is the
    snapshot's `stop_type`-classified Silver `stops`; `service_days` is the
    expanded service calendar (`service_calendar.py`), or `None` if the feed has
    no calendar — edges are still built, just without per-day weights."""
    lazy = {name: t.lazy() for name, t in tables.items()}
    stops = assign_stations(stops)
    stations = build_stations(stops)

    nodes = stations.filter(pl.col("station_type") != "external").select(list(NODE_COLUMNS))
    stop_station = stops.select("stop_id", "station_id").join(
        nodes.select("station_id"), on="station_id", how="semi"
    )

    diagnostics = {
        "hops_considered": 0,
        "intra_station_hops": 0,
        "duplicate_stop_time_rows": 0,
        "negative_runtime_hops": 0,
        "broken_sequence_trips": 0,
    }
    edges, trip_weights = _build_edges_and_weights(lazy, stop_station, diagnostics)
    weights = _edge_weights(trip_weights, service_days)

    coords = nodes.select("station_id", "station_key", "station_lat", "station_lon")
    avg_daily = weights.group_by("edge_key").agg(
        (pl.col("trips_per_day").sum() / 7).alias("avg_daily_trips")
    )
    edges = (
        edges.join(
            coords.rename(
                {
                    "station_id": "source_station_id",
                    "station_key": "source_station_key",
                    "station_lat": "_lat1",
                    "station_lon": "_lon1",
                }
            ),
            on="source_station_id",
        )
        .join(
            coords.rename(
                {
                    "station_id": "target_station_id",
                    "station_key": "target_station_key",
                    "station_lat": "_lat2",
                    "station_lon": "_lon2",
                }
            ),
            on="target_station_id",
        )
        .with_columns(
            _haversine_m(pl.col("_lat1"), pl.col("_lon1"), pl.col("_lat2"), pl.col("_lon2")).alias(
                "distance_m"
            )
        )
        .join(avg_daily, on="edge_key", how="left")
        .select(
            "edge_key",
            "source_station_id",
            "target_station_id",
            "source_station_key",
            "target_station_key",
            "mode",
            "trip_count",
            "route_count",
            "line_count",
            "avg_daily_trips",
            "mean_runtime_s",
            "distance_m",
        )
        .sort("source_station_id", "target_station_id", "mode")
    )

    transfer_edges = _transfer_edges(
        typed("transfers", lazy["transfers"]) if "transfers" in lazy else None,
        stop_station,
        nodes,
    )
    node_metrics, corridors, info = compute_analytics(nodes, edges, transfer_edges)
    diagnostics |= info
    diagnostics["nodes"] = nodes.height
    return TransitGraph(
        nodes=nodes,
        edges=edges,
        edge_weights=weights,
        transfer_edges=transfer_edges,
        node_metrics=node_metrics,
        busiest_corridors=corridors,
        diagnostics=diagnostics,
    )
