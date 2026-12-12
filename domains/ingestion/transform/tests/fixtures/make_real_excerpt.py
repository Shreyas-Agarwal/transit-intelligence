"""Regenerates `real_excerpt/` — a tiny, real slice of a Bronze snapshot (every
column a string, exactly as Bronze stores it) so tests see real value shapes:
`25:10:00` times, sloid stop ids, `Parent...` stations, extended route types.

    uv run python tests/fixtures/make_real_excerpt.py [bronze_snapshot_dir]

Deterministic for a given snapshot. Not run by the test suite.
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

HERE = Path(__file__).parent
DEFAULT = HERE.parents[4] / "data" / "bronze" / "static" / "latest"
OUT = HERE / "real_excerpt"


def main(snapshot: Path) -> None:
    def scan(name: str) -> pl.LazyFrame:
        return pl.scan_parquet(snapshot / f"{name}.parquet")

    stops = scan("stops").collect()
    zurich = stops.filter(
        pl.col("stop_lat").cast(pl.Float64).is_between(47.32, 47.46)
        & pl.col("stop_lon").cast(pl.Float64).is_between(8.44, 8.63)
    ).select("stop_id")
    hb = stops.filter(pl.col("didok") == "8503000").select("stop_id")

    routes = scan("routes").collect()
    trips = scan("trips").collect()
    st = scan("stop_times")

    def pick(stop_ids: pl.DataFrame, route_filter: pl.Expr | None, n: int) -> pl.DataFrame:
        ids = st.join(stop_ids.lazy(), on="stop_id", how="semi").select("trip_id").unique()
        t = trips.lazy().join(ids, on="trip_id", how="semi")
        if route_filter is not None:
            t = t.join(routes.lazy().filter(route_filter).select("route_id"), on="route_id")
        return t.sort("trip_id").head(n).select("trip_id").collect()

    rail = pick(hb, pl.col("route_type").cast(pl.Int32).is_between(100, 199), 5)
    tram = pick(zurich, pl.col("route_type").cast(pl.Int32).is_between(900, 999), 6)
    bus = pick(zurich, pl.col("route_type").cast(pl.Int32).is_between(700, 799), 5)
    late_ids = (
        st.filter(pl.col("departure_time").str.slice(0, 2).cast(pl.Int32, strict=False) >= 24)
        .join(zurich.lazy(), on="stop_id", how="semi")
        .select("trip_id")
        .unique()
        .sort("trip_id")
        .head(4)
        .collect()
    )
    chosen = pl.concat([rail, tram, bus, late_ids]).unique()

    e_trips = trips.join(chosen, on="trip_id", how="semi")
    e_st = st.join(chosen.lazy(), on="trip_id", how="semi").collect()
    used_stops = e_st.select("stop_id").unique()
    e_stops = stops.join(used_stops, on="stop_id", how="semi")
    parents = e_stops.select(pl.col("parent_station").alias("stop_id")).drop_nulls().unique()
    e_stops = pl.concat([e_stops, stops.join(parents, on="stop_id", how="semi")]).unique("stop_id")
    e_routes = routes.join(e_trips.select("route_id").unique(), on="route_id", how="semi")
    services = e_trips.select("service_id").unique()

    tables = {
        "stops": e_stops,
        "trips": e_trips,
        "stop_times": e_st,
        "routes": e_routes,
        "agency": scan("agency")
        .join(e_routes.lazy().select("agency_id").unique(), on="agency_id", how="semi")
        .collect(),
        "calendar": scan("calendar").join(services.lazy(), on="service_id", how="semi").collect(),
        "calendar_dates": scan("calendar_dates")
        .join(services.lazy(), on="service_id", how="semi")
        .sort("service_id", "date")
        .head(60)
        .collect(),
        "transfers": scan("transfers")
        .join(used_stops.lazy().rename({"stop_id": "from_stop_id"}), on="from_stop_id", how="semi")
        .join(used_stops.lazy().rename({"stop_id": "to_stop_id"}), on="to_stop_id", how="semi")
        .head(200)
        .collect(),
        "feed_info": scan("feed_info").collect(),
    }
    OUT.mkdir(exist_ok=True)
    for name, df in tables.items():
        df.write_parquet(OUT / f"{name}.parquet")
        print(f"{name}: {df.height} rows")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT)
