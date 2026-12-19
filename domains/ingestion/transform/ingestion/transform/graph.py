"""Canonical transit network (ADR 0015).

The model, at **station** grain (platforms rolled up via `stations.py`):

* **Nodes** — one per station that at least one trip calls at. The graph is national: there is
  no region, and a city is a view of it.
* **Edges** — one directed edge per `(source_station, target_station, mode)`,
  derived from consecutive `stop_sequence` pairs of every trip in the feed.
  Trip order is authoritative; nothing is inferred from geometry. A hop whose
  two ends are the same station (a platform change within one station) is not
  an edge.
* **Edge weights** — `edge_weights`: average trips per day for each
  `(edge, weekday, time band)` over the feed's service calendar
  (`service_calendar.py`), plus `implied_average_headway_min`
  (band length over trips per day: service intensity, not departure intervals).
  Edges themselves carry
  feed-wide counts, mean scheduled runtime and great-circle distance.
* **Geometry** — `edge_geometry`: a line per edge (`geometry.py`, ADR 0017).
* **Transfers** — `transfer_edges`: walking links between *different* stations
  from the feed's `transfers` table, with their minimum transfer time.
* **Analytics** — `node_metrics` and `busiest_corridors` (`analytics.py`).

Memory: trips are processed one `stop_times` bucket at a time (`partitions.py`; a trip's rows
all land in one bucket, so consecutive-stop pairing is exact). Sorting the whole ~50M-row
`stop_times` at once needs ~7-8 GB; per bucket the peak stays inside ~3 GB.

Tolerance: a trip whose stop order can't be trusted (an unusable
`stop_sequence`, or one sequence number naming two different stops) contributes
no edges, because pairing its remaining rows would invent links. Repeated rows
for the same stop are de-duplicated and negative runtimes are nulled. All of
these are counted in `TransitGraph.diagnostics` rather than failing the run.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

import polars as pl

from .analytics import compute_analytics
from .contract import typed
from .geometry import build_edge_geometry, haversine_m
from .ids import with_stable_key
from .modes import mode_family
from .partitions import ordered_trips, typed_buckets
from .places import build_places, places_info
from .runlog import memory_note
from .service_calendar import weekday_date_counts
from .source import source_id
from .stations import assign_stations, build_stations
from .tables import Tables

# (name, first hour inclusive, last hour exclusive) of the *source* departure,
# on the 24h clock — service-day hours >= 24 wrap into `night`.
logger = logging.getLogger(__name__)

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
    "station_id_basis",
    "n_stops",
)


@dataclass
class TransitGraph:
    nodes: pl.DataFrame
    edges: pl.DataFrame
    edge_geometry: pl.DataFrame
    edge_weights: pl.DataFrame
    transfer_edges: pl.DataFrame
    node_metrics: pl.DataFrame
    busiest_corridors: pl.DataFrame
    diagnostics: dict[str, int] = field(default_factory=dict)
    # National builds only; a city view does not carry places.
    places: pl.DataFrame = field(default_factory=pl.DataFrame)
    station_place: pl.DataFrame = field(default_factory=pl.DataFrame)

    def artifacts(self) -> dict[str, pl.DataFrame]:
        return {
            "nodes": self.nodes,
            "edges": self.edges,
            "edge_geometry": self.edge_geometry,
            "edge_weights": self.edge_weights,
            "transfer_edges": self.transfer_edges,
            "node_metrics": self.node_metrics,
            "busiest_corridors": self.busiest_corridors,
            "places": self.places,
            "station_place": self.station_place,
        }


def _band(departure_secs: pl.Expr) -> pl.Expr:
    hour = (departure_secs // 3600) % 24
    expr = pl.when(departure_secs.is_null()).then(None)
    for name, _start, end in BANDS[:-1]:
        expr = expr.when(hour < end).then(pl.lit(name))
    return expr.otherwise(pl.lit(BANDS[-1][0]))


def _ensure(lf: pl.LazyFrame, columns: dict[str, pl.DataType]) -> pl.LazyFrame:
    present = set(lf.collect_schema().names())
    missing = [pl.lit(None, dtype=t).alias(c) for c, t in columns.items() if c not in present]
    return lf.with_columns(missing) if missing else lf


def _edge_columns(rows: pl.DataFrame) -> pl.DataFrame:
    """The columns the graph reads, always present. An unusable `stop_sequence` stays as a null
    row, so the caller can see which trips have a hole in their stop order."""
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


def _empty_edge_totals() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "source_station_id": pl.String,
            "target_station_id": pl.String,
            "mode": pl.String,
            "trip_count": pl.UInt32,
            "routes": pl.List(pl.String),
            "lines": pl.List(pl.Int64),
            "runtime_sum": pl.Int64,
            "runtime_n": pl.UInt32,
        }
    )


def _fold_edges(total: pl.DataFrame | None, part: pl.DataFrame, keys: list[str]) -> pl.DataFrame:
    """Adds one bucket's edge counts to the running totals. Folding as each bucket is read keeps
    one row per edge, rather than one per edge and bucket, which for the country is several
    gigabytes. A trip is in one bucket only, so trip counts add exactly; routes and lines are
    unions."""
    both = part if total is None else pl.concat([total, part])
    return both.group_by(keys).agg(
        pl.col("trip_count").sum(),
        pl.col("routes").explode(empty_as_null=False).unique(),
        pl.col("lines").explode(empty_as_null=False).unique(),
        pl.col("runtime_sum").sum(),
        pl.col("runtime_n").sum(),
    )


def _bucket_trips(trips: pl.LazyFrame, rows: pl.DataFrame) -> pl.DataFrame:
    """The trips of one bucket, without holding the whole trips table."""
    return trips.join(rows.lazy().select("trip_id").unique(), on="trip_id", how="semi").collect(
        engine="streaming"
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
    buckets: Iterable[pl.DataFrame],
    served_stops: set[str],
    per_service: pl.DataFrame | None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`(edges, weighted)`: edges at `(source, target, mode)` grain with feed-wide counts, and
    `(edge_key, dow, band, weighted)` where `weighted` is the sum over services of trips times
    the dates that service runs on that weekday (`per_service`, from `weekday_date_counts`).

    The service is folded in bucket by bucket: keeping a row per edge, service and band for the
    whole country needs far more than 3 GB, and `_edge_weights` only needs the sums."""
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

    edge_total: pl.DataFrame | None = None
    weight_total: pl.DataFrame | None = None
    keys = ["source_station_id", "target_station_id", "mode"]

    for number, rows in enumerate(buckets):
        logger.info("graph bucket %d%s", number, memory_note())
        served_stops.update(rows["stop_id"].drop_nulls().unique().to_list())
        rows = _edge_columns(rows)
        deduped, broken, duplicates = ordered_trips(rows)
        diagnostics["broken_sequence_trips"] += broken
        diagnostics["duplicate_stop_time_rows"] += duplicates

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
            hops.join(_bucket_trips(trips, rows), on="trip_id", how="left")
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

        edge_total = _fold_edges(
            edge_total,
            joined.group_by(keys).agg(
                pl.col("trip_id").n_unique().alias("trip_count"),
                pl.col("route_id").drop_nulls().unique().alias("routes"),
                pl.col("line_key").drop_nulls().unique().alias("lines"),
                pl.col("_runtime").sum().alias("runtime_sum"),
                pl.col("_runtime").count().alias("runtime_n"),
            ),
            keys,
        )
        if per_service is not None:
            part = (
                joined.filter(pl.col("_band").is_not_null() & pl.col("service_id").is_not_null())
                .group_by([*keys, "service_id", "_band"])
                .agg(pl.col("trip_id").n_unique().alias("trips"))
                .rename({"_band": "band"})
                .join(per_service, on="service_id", how="inner")
                .group_by([*keys, "dow", "band"])
                .agg((pl.col("trips").cast(pl.Float64) * pl.col("n_dates")).sum().alias("weighted"))
            )
            weight_total = (
                part
                if weight_total is None
                else pl.concat([weight_total, part])
                .group_by([*keys, "dow", "band"])
                .agg(pl.col("weighted").sum())
            )

    totals = edge_total if edge_total is not None else _empty_edge_totals()
    edges = (
        totals.with_columns(
            pl.col("trip_count").cast(pl.UInt32),
            pl.col("routes").list.len().cast(pl.UInt32).alias("route_count"),
            pl.col("lines").list.len().cast(pl.UInt32).alias("line_count"),
            pl.when(pl.col("runtime_n") > 0)
            .then(pl.col("runtime_sum") / pl.col("runtime_n"))
            .otherwise(None)
            .alias("mean_runtime_s"),
        )
        .drop("runtime_sum", "runtime_n", "routes", "lines")
        .sort(keys)
    )
    edges = with_stable_key(edges, "edge_key", "edge", keys, source_id())

    weighted = (
        weight_total.join(edges.select(*keys, "edge_key"), on=keys, how="inner").select(
            "edge_key", "dow", "band", "weighted"
        )
        if weight_total is not None
        else pl.DataFrame(
            schema={"edge_key": pl.Int64, "dow": pl.Int8, "band": pl.String, "weighted": pl.Float64}
        )
    )
    return edges, weighted


def _edge_weights(weighted: pl.DataFrame, per_weekday: pl.DataFrame | None) -> pl.DataFrame:
    """Average trips per day for each `(edge, ISO weekday, band)`: the weighted sum from
    `_build_edges_and_weights` divided by the number of distinct dates of that weekday with any
    service."""
    if per_weekday is None or weighted.is_empty():
        return _empty_weights()
    return (
        weighted.lazy()
        .join(per_weekday.lazy(), on="dow", how="inner")
        .with_columns((pl.col("weighted") / pl.col("n_total")).alias("trips_per_day"))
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
            haversine_m(pl.col("_lat1"), pl.col("_lon1"), pl.col("_lat2"), pl.col("_lon2")).alias(
                "distance_m"
            )
        )
        .select(list(schema))
        .sort("source_station_id", "target_station_id")
    )


def structure_info(
    nodes: pl.DataFrame, edges: pl.DataFrame, transfers: pl.DataFrame
) -> dict[str, int]:
    """Check what the network promises: one node per station, one edge per station
    pair and mode, and every edge and transfer ends at a node. A breach is a bug in
    the build, so it raises rather than being counted. Returns counts for the
    diagnostics."""
    ids = nodes["station_id"]
    if ids.n_unique() != nodes.height:
        raise ValueError("graph has more than one node for a station")
    if edges.select("source_station_id", "target_station_id", "mode").n_unique() != edges.height:
        raise ValueError("graph has more than one edge for a station pair and mode")
    if edges["edge_key"].n_unique() != edges.height:
        raise ValueError("graph edge keys are not unique")
    for frame, name in ((edges, "edge"), (transfers, "transfer")):
        ends = pl.concat([frame["source_station_id"], frame["target_station_id"]])
        if not ends.is_in(ids.implode()).all():
            raise ValueError(f"a {name} ends at a station that is not a node")
    linked = pl.concat(
        [
            edges["source_station_id"],
            edges["target_station_id"],
            transfers["source_station_id"],
            transfers["target_station_id"],
        ]
    ).unique()
    return {
        "self_loop_edges": int((edges["source_station_id"] == edges["target_station_id"]).sum()),
        "stations_without_links": int(ids.is_in(linked.implode()).not_().sum()),
    }


def build_transit_graph(
    tables: Tables,
    stops: pl.DataFrame,
    service_days: pl.DataFrame | pl.LazyFrame | None = None,
    stop_time_buckets: Iterable[pl.DataFrame] | None = None,
) -> TransitGraph:
    """`tables` is the full Bronze snapshot (lazy, as loaded by
    `pipeline._load_tables`, or eager frames in tests); `stops` is the
    snapshot's classified Silver `stops`; `service_days` is the
    expanded service calendar (`service_calendar.py`), or `None` if the feed has
    no calendar — edges are still built, just without per-day weights. `stop_time_buckets` are the
    typed `stop_times` partitions (`partitions.read_buckets`); without them the buckets are cut
    from `tables["stop_times"]`."""
    lazy = {name: t.lazy() for name, t in tables.items()}
    stops = assign_stations(stops)
    stations = build_stations(stops)

    stop_station = stops.select("stop_id", "station_id")

    diagnostics = {
        "hops_considered": 0,
        "intra_station_hops": 0,
        "duplicate_stop_time_rows": 0,
        "negative_runtime_hops": 0,
        "broken_sequence_trips": 0,
    }
    if stop_time_buckets is None:
        stop_time_buckets = (frame for _, frame in typed_buckets(lazy["stop_times"]))
    served_stops: set[str] = set()
    per_service, per_weekday = (
        weekday_date_counts(service_days) if service_days is not None else (None, None)
    )
    edges, weighted = _build_edges_and_weights(
        lazy, stop_station, diagnostics, stop_time_buckets, served_stops, per_service
    )
    served_stations = stops.filter(pl.col("stop_id").is_in(list(served_stops)))["station_id"]
    nodes = stations.filter(pl.col("station_id").is_in(served_stations.implode())).select(
        list(NODE_COLUMNS)
    )
    stop_station = stop_station.join(nodes.select("station_id"), on="station_id", how="semi")
    logger.info("edges built%s", memory_note())
    weights = _edge_weights(weighted, per_weekday)
    logger.info("edge weights built%s", memory_note())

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
            haversine_m(pl.col("_lat1"), pl.col("_lon1"), pl.col("_lat2"), pl.col("_lon2")).alias(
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
    logger.info("transfers built%s", memory_note())
    edge_geometry, geometry_info = build_edge_geometry(nodes, edges)
    logger.info("geometry built%s", memory_note())
    diagnostics |= geometry_info
    node_metrics, corridors, info = compute_analytics(nodes, edges, transfer_edges)
    diagnostics |= info
    logger.info("analytics done%s", memory_note())
    diagnostics["nodes"] = nodes.height
    diagnostics |= structure_info(nodes, edges, transfer_edges)
    places, station_place = build_places(nodes, transfer_edges)
    diagnostics |= places_info(places, station_place)
    return TransitGraph(
        nodes=nodes,
        edges=edges,
        edge_geometry=edge_geometry,
        edge_weights=weights,
        transfer_edges=transfer_edges,
        node_metrics=node_metrics,
        busiest_corridors=corridors,
        places=places,
        station_place=station_place,
        diagnostics=diagnostics,
    )
