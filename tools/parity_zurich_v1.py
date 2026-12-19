"""Parity check of Sprint 07, Objective 5: the `zurich-v1` city view against the `v1.0.0` output.

Compares, on snapshot gtfs_fp2026_20261210, the contract 3 Zurich graph and subset
(`data/silver/graph`, `data/silver/static`, which `v1.0.0` was built from) with the contract 4
city view (`data/silver/ch-opentransportdata/city/zurich-v1`), and the files the site was
published from (`domains/web/static/data`) with the contract 3 graph.

Station and edge keys are hashes that differ between the contracts, so everything is joined on
station ids and mode. Run from the repository root:
`uv run --project domains/ingestion/transform python tools/parity_zurich_v1.py`.
Contract 3 Silver is deleted once the check is written up, and then this cannot run.
"""

from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = "gtfs_fp2026_20261210"
OLD = ROOT / "data/silver/graph" / SNAPSHOT
OLD_STATIC = ROOT / "data/silver/static" / SNAPSHOT
NEW = ROOT / "data/silver/ch-opentransportdata/city/zurich-v1/latest"
WEB = ROOT / "domains/web/static/data"
EDGE = ["source_station_id", "target_station_id", "mode"]
TOLERANCE = 1e-5


def read(directory: Path, name: str) -> pl.DataFrame:
    return pl.read_parquet(directory / f"{name}.parquet")


def stations() -> None:
    old, new = read(OLD, "nodes"), read(NEW, "nodes")
    both = old.join(new, on="station_id", suffix="_n")
    print("stations", old.height, new.height)
    print(
        "  only old",
        old.join(new, on="station_id", how="anti").height,
        "only new",
        new.join(old, on="station_id", how="anti").height,
    )
    print(
        "  differing name",
        both.filter(pl.col("station_name") != pl.col("station_name_n")).height,
        "lat",
        both.filter(
            (pl.col("station_lat") - pl.col("station_lat_n")).abs() > 1e-9
        ).height,
        "lon",
        both.filter(
            (pl.col("station_lon") - pl.col("station_lon_n")).abs() > 1e-9
        ).height,
        "n_stops",
        both.filter(pl.col("n_stops") != pl.col("n_stops_n")).height,
    )
    print(
        both.group_by("network_relation", "relation")
        .len()
        .sort("network_relation", "relation")
    )
    flipped = both.filter(
        (pl.col("network_relation") == "internal") & (pl.col("relation") == "boundary")
    )
    print(flipped.select("station_id", "station_name", "station_lat", "station_lon"))


def edges() -> None:
    old, new = read(OLD, "edges"), read(NEW, "edges")
    both = old.join(new, on=EDGE, suffix="_n")
    print("edges", old.height, new.height)
    print(
        "  only old",
        old.join(new, on=EDGE, how="anti").height,
        "only new",
        new.join(old, on=EDGE, how="anti").height,
    )
    for column in (
        "trip_count",
        "route_count",
        "line_count",
        "mean_runtime_s",
        "distance_m",
        "avg_daily_trips",
    ):
        differing = both.filter(
            (pl.col(column) - pl.col(f"{column}_n")).abs() > 1e-6
        ).height
        print(f"  {column} differs on {differing}")
    inside = set(
        read(NEW, "nodes").filter(pl.col("relation") == "inside")["station_id"]
    )
    differing = both.filter(
        (pl.col("avg_daily_trips") - pl.col("avg_daily_trips_n")).abs() > 1e-6
    )
    ratio = differing["avg_daily_trips_n"] / differing["avg_daily_trips"]
    print(
        "  avg_daily_trips differing edges touching an inside station:",
        differing.filter(
            pl.col("source_station_id").is_in(inside)
            | pl.col("target_station_id").is_in(inside)
        ).height,
        "| total old",
        old["avg_daily_trips"].sum(),
        "new",
        new["avg_daily_trips"].sum(),
        "| largest ratio",
        ratio.max(),
    )


def weights() -> None:
    old_edges, new_edges = read(OLD, "edges"), read(NEW, "edges")
    old = read(OLD, "edge_weights").join(
        old_edges.select("edge_key", *EDGE), on="edge_key"
    )
    new = read(NEW, "edge_weights").join(
        new_edges.select("edge_key", *EDGE), on="edge_key"
    )
    key = [*EDGE, "dow", "band"]
    full = old.join(new, on=key, how="full", suffix="_n", coalesce=True)
    both = full.filter(
        pl.col("trips_per_day").is_not_null() & pl.col("trips_per_day_n").is_not_null()
    )
    inside = set(
        read(NEW, "nodes").filter(pl.col("relation") == "inside")["station_id"]
    )
    touches = new_edges.select(
        *EDGE,
        (
            pl.col("source_station_id").is_in(inside)
            | pl.col("target_station_id").is_in(inside)
        ).alias("touches_inside"),
    )
    print("weights", old.height, new.height)
    print(
        "  only old",
        full.filter(pl.col("trips_per_day_n").is_null()).height,
        "only new",
        full.filter(pl.col("trips_per_day").is_null()).height,
        "both",
        both.height,
    )
    differing = both.filter(
        (pl.col("trips_per_day") - pl.col("trips_per_day_n")).abs() > TOLERANCE
    )
    print(
        "  differing rows",
        differing.height,
        "lower in the view:",
        differing.filter(pl.col("trips_per_day_n") < pl.col("trips_per_day")).height,
    )
    print(
        differing.join(touches, on=EDGE)
        .group_by("touches_inside")
        .agg(pl.len().alias("rows"), pl.struct(EDGE).n_unique().alias("edges"))
    )
    print(
        both.join(touches, on=EDGE)
        .group_by("touches_inside")
        .len()
        .rename({"len": "rows both"})
    )


def trips_per_day() -> None:
    trips = read(OLD_STATIC, "trips").select("service_id")
    days = read(OLD_STATIC, "service_days")
    old = (
        days.join(trips.group_by("service_id").len(), on="service_id")
        .group_by("date")
        .agg(pl.col("len").sum().alias("trips"))
        .with_columns(pl.col("date").dt.weekday().cast(pl.Int8).alias("dow"))
        .group_by("dow")
        .agg(pl.col("trips").mean().alias("old"))
    )
    new = read(NEW, "trips_per_day").rename({"trips_per_day": "new"})
    print("trips", trips.height)
    print(
        old.join(new, on="dow")
        .with_columns((pl.col("new") - pl.col("old")).alias("difference"))
        .sort("dow")
    )


def published() -> None:
    nodes, edges, weights = read(WEB, "nodes"), read(WEB, "edges"), read(WEB, "weights")
    old_nodes, old_edges = read(OLD, "nodes"), read(OLD, "edges")
    old_weights = read(OLD, "edge_weights").select(
        "edge_key", "dow", "band", "trips_per_day"
    )
    joined = weights.join(
        old_weights,
        on=["edge_key", "dow", "band"],
        how="full",
        suffix="_o",
        coalesce=True,
    )
    unequal = joined.filter(
        pl.col("trips_per_day").is_null()
        | pl.col("trips_per_day_o").is_null()
        | ((pl.col("trips_per_day") - pl.col("trips_per_day_o")).abs() > 1e-9)
    )
    print(
        "published files against the contract 3 graph: stations",
        nodes.height,
        old_nodes.height,
        "same keys",
        set(nodes["station_key"]) == set(old_nodes["station_key"]),
        "| edges",
        edges.height,
        old_edges.height,
        "same keys",
        set(edges["edge_key"]) == set(old_edges["edge_key"]),
        "| weights",
        weights.height,
        old_weights.height,
        "unequal rows",
        unequal.height,
        "| inside stations",
        nodes["inside"].sum(),
    )


if __name__ == "__main__":
    pl.Config.set_tbl_rows(40)
    pl.Config.set_tbl_cols(20)
    for check in (stations, edges, weights, trips_per_day, published):
        check()
