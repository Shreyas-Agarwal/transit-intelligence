"""The routing engine's input for one service date (Sprint 08, Objective 2).

The engine (`domains/ingestion/extract/access`, Rust) does no joins. This module prepares what it
needs, flat, for one date:

* `stations.parquet`: `station_idx`, `station_id`, `place_idx`, `lat`, `lon`, `dest`. The index is
  the position in the sorted station ids, so a result refers to a station by a small number. `dest`
  is whether the station's place counts as a destination: its centre is in Switzerland. Foreign
  stations carry journeys but are not counted as places reached.
* `routes.parquet`: `route_key` (the station pattern), `position`, `station_idx`. The ordered
  stations of each route. Trips of one route call at the same stations in the same order.
* `trips.parquet`: `route_key`, `mode` (index into `meta.json` modes), `trip_id`, `arrival_secs`
  and `departure_secs` (lists aligned to the route), in seconds from 00:00 of the date.
* `transfers.parquet`: `from_idx`, `to_idx`, `secs`: walking between stations (feed transfers).
* `meta.json`: the date, the snapshot, the modes, counts.

**Frequencies.** A trip with a `frequencies` entry is a template: the feed gives one run, and the
service is that run repeated every `headway_secs` from `start_secs` to (not including) `end_secs`.
The Swiss feed uses it for cable cars, funiculars and a few ferries (1,715 trips). Each template is
expanded into its departures, so a lift that runs every minute is not a single run a day. The times
are as given even when `exact_times` is 0.

**Service days.** A GTFS time may exceed 24:00:00: the trip belongs to the day it starts. So a
date's timetable is the trips running that date; plus the previous date's trips that are still
running after midnight, shifted by -86400 s; plus the next date's trips that leave early in the
morning, shifted by +86400 s, so that a late evening search can ride them.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
from pathlib import Path

import polars as pl

from .access_geo import locate
from .silver_paths import access_root, graph_root, silver_root

logger = logging.getLogger(__name__)

DAY = 86_400
# A trip of the next date is useful to a search of this date only if it leaves in the first hours.
NEXT_DAY_HORIZON = 6 * 3600
DEFAULT_TRANSFER_S = 120


def _shift(column: str, secs: int) -> pl.Expr:
    return pl.col(column).list.eval(pl.element() + secs)


def _offset(column: str) -> pl.Expr:
    """The times of a trip moved by its own `_offset` (a column; `list.eval` cannot see columns)."""
    return (pl.col(column) + pl.col("_offset")).alias(column)


def _active(service_days: pl.LazyFrame, date: dt.date) -> pl.LazyFrame:
    return service_days.filter(pl.col("date") == date).select("service_id").unique()


def build_bundle(version: str, date: dt.date, out: Path | None = None) -> Path:
    static = silver_root() / version
    graph = graph_root() / version
    out = out or access_root() / version / "timetable" / date.isoformat()
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    nodes = pl.read_parquet(graph / "nodes.parquet").sort("station_id")
    places = pl.read_parquet(graph / "places.parquet").sort("place_id").with_row_index("place_idx")
    _, place_in_ch = locate(places["place_lat"], places["place_lon"])
    places = places.with_columns(place_in_ch.alias("dest"))
    stations = (
        nodes.join(pl.read_parquet(graph / "station_place.parquet"), on="station_id")
        .join(places.select("place_id", "place_idx", "dest"), on="place_id")
        .sort("station_id")
        .with_row_index("station_idx")
        .select(
            "station_idx",
            "station_id",
            "place_idx",
            pl.col("station_lat").alias("lat"),
            pl.col("station_lon").alias("lon"),
            "dest",
        )
    )
    stations.write_parquet(tmp / "stations.parquet")
    index = stations.select("station_id", "station_idx")

    service_days = pl.scan_parquet(static / "service_days" / "part=*.parquet")
    variants = [
        (_active(service_days, date), 0),
        (_active(service_days, date - dt.timedelta(days=1)), -DAY),
        (_active(service_days, date + dt.timedelta(days=1)), DAY),
    ]

    routes = pl.read_parquet(static / "routes.parquet", columns=["route_id", "mode"])
    modes = sorted(routes["mode"].unique().to_list())
    mode_idx = pl.DataFrame({"mode": modes, "mode_idx": list(range(len(modes)))}).cast(
        {"mode_idx": pl.UInt8}
    )
    trips = (
        pl.read_parquet(static / "trips.parquet", columns=["trip_id", "service_id", "route_id"])
        .join(routes, on="route_id")
        .join(mode_idx, on="mode")
        .select("trip_id", "service_id", "mode_idx")
    )
    patterns = pl.read_parquet(
        static / "patterns.parquet", columns=["pattern_key", "station_pattern_key"]
    )

    frequencies_path = static / "frequencies.parquet"
    frequencies = (
        pl.read_parquet(frequencies_path)
        if frequencies_path.exists()
        else pl.DataFrame(
            schema={
                "trip_id": pl.String,
                "start_secs": pl.Int32,
                "end_secs": pl.Int32,
                "headway_secs": pl.Int32,
            }
        )
    )
    # Frequency templates: the offsets (seconds after the template's first departure) of each run.
    frequency_offsets = frequencies.select(
        "trip_id",
        pl.int_ranges("start_secs", "end_secs", "headway_secs", dtype=pl.Int32).alias("_runs"),
    )

    kept: list[pl.DataFrame] = []
    for bucket in sorted((static / "trip_times").glob("bucket=*.parquet")):
        times = (
            pl.read_parquet(bucket)
            .join(trips, on="trip_id")
            .join(patterns, on="pattern_key")
            .rename({"station_pattern_key": "route_key"})
            .join(frequency_offsets, on="trip_id", how="left")
            .with_columns(
                pl.when(pl.col("_runs").is_null())
                .then(pl.lit([0], dtype=pl.List(pl.Int32)))
                .otherwise(pl.col("_runs") - pl.col("departure_secs").list.first())
                .alias("_offset")
            )
            .drop("_runs")
            .explode("_offset", empty_as_null=True, keep_nulls=True)
            .filter(pl.col("_offset").is_not_null())
        )
        for active, shift in variants:
            part = times.join(active.collect(), on="service_id").with_columns(
                _offset("arrival_secs"), _offset("departure_secs")
            )
            if shift < 0:
                part = part.filter(pl.col("arrival_secs").list.max() >= DAY)
            elif shift > 0:
                part = part.filter(pl.col("departure_secs").list.first() < NEXT_DAY_HORIZON)
            if part.height:
                kept.append(
                    part.with_columns(
                        _shift("arrival_secs", shift), _shift("departure_secs", shift)
                    )
                    .with_columns(pl.lit(shift // DAY).cast(pl.Int8).alias("day_shift"))
                    .select(
                        "route_key",
                        "mode_idx",
                        "trip_id",
                        "day_shift",
                        "arrival_secs",
                        "departure_secs",
                    )
                )
    trips_out = pl.concat(kept).rename({"mode_idx": "mode"})
    trips_out.write_parquet(tmp / "trips.parquet")

    route_stops = (
        pl.read_parquet(static / "station_pattern_stops.parquet")
        .rename({"station_pattern_key": "route_key"})
        .join(index, on="station_id")
        .join(trips_out.select("route_key").unique(), on="route_key")
        .select("route_key", "position", "station_idx")
        .sort("route_key", "position")
    )
    route_stops.write_parquet(tmp / "routes.parquet")

    transfers = (
        pl.read_parquet(graph / "transfer_edges.parquet")
        .join(
            index.rename({"station_id": "source_station_id", "station_idx": "from_idx"}),
            on="source_station_id",
        )
        .join(
            index.rename({"station_id": "target_station_id", "station_idx": "to_idx"}),
            on="target_station_id",
        )
        .select(
            "from_idx",
            "to_idx",
            pl.col("min_transfer_time_s").fill_null(DEFAULT_TRANSFER_S).alias("secs"),
        )
    )
    transfers.write_parquet(tmp / "transfers.parquet")

    meta = {
        "snapshot": version,
        "date": date.isoformat(),
        "modes": modes,
        "stations": stations.height,
        "places": places.height,
        "destination_places": int(places["dest"].sum()),
        "routes": route_stops["route_key"].n_unique(),
        "trips": trips_out.height,
        "transfers": transfers.height,
    }
    (tmp / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    shutil.rmtree(out, ignore_errors=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.rename(out)
    logger.info("timetable for %s: %s", date, meta)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Prepare the routing engine's input for a date")
    parser.add_argument("date", help="YYYY-MM-DD")
    parser.add_argument("--version", default=None, help="snapshot; default: latest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    version = args.version or (silver_root() / "latest").resolve().name
    print(build_bundle(version, dt.date.fromisoformat(args.date)))


if __name__ == "__main__":
    main()
