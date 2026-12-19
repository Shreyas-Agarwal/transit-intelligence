"""Controlled delay experiments over one service day.

`python -m ingestion.transform.cascade_experiments --date 2026-12-09` sweeps each
hour of the day as `cascade_sweep.py` does, and longer delays in a few of the
hours, then reads the same cases several ways:

* **time**: the same holds at different hours;
* **position**: early against late along the trip;
* **duration**: how what is passed on grows with the delay;
* **place**: where delays do the most from (sources), against where the lateness
  lands (sinks), in total and for each scheduled departure.

It writes `runs.parquet`, `stations.parquet` and `experiments.json`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import sys
from collections import Counter
from dataclasses import asdict

import polars as pl

from .cascade import Assumptions
from .cascade_sweep import load_peak, sweep
from .city import City, get_city
from .silver_paths import cascade_root, silver_root

log = logging.getLogger(__name__)

# Injected at every hour, and also at the deep hours.
DELAYS_S = (180, 300, 480)
LONG_DELAYS_S = (600, 900, 1200, 1800)
HOURS = tuple(range(6, 23))
DEEP_HOURS = (7, 11)
# The delay the hours, positions and places are compared at.
REFERENCE_S = 300
# Fewer cases than this at a station say little about it.
MIN_CASES = 10
# What makes a hold "the same" at another hour.
SAME_HOLD = ["line", "headsign", "station_id"]


def _measures() -> list[pl.Expr]:
    return [
        pl.len().alias("cases"),
        (pl.col("trips_hit") == 0).mean().alias("share_reaching_nobody"),
        pl.col("trips_hit").mean().alias("trips_hit"),
        pl.col("trips_hit").quantile(0.9).alias("trips_hit_p90"),
        (pl.col("passed_on_s").mean() / 60).alias("passed_on_min"),
        pl.col("unfinished").sum().alias("unfinished"),
    ]


def by_hour(runs: pl.DataFrame) -> list[dict]:
    """Each hour as it is, and on the holds that exist in every hour alike."""
    at = runs.filter(pl.col("delay_s") == REFERENCE_S)
    hours = at["hour"].n_unique()
    everywhere = (
        at.group_by(SAME_HOLD)
        .agg(seen=pl.col("hour").n_unique())
        .filter(pl.col("seen") == hours)
        .select(SAME_HOLD)
    )
    # Averaged per hold first, so that a busier hour does not weigh a line more.
    matched = (
        at.join(everywhere, on=SAME_HOLD, how="semi")
        .group_by("hour", *SAME_HOLD)
        .agg(pl.col("trips_hit").mean(), pl.col("passed_on_s").mean())
        .group_by("hour")
        .agg(
            same_holds=pl.len(),
            same_trips_hit=pl.col("trips_hit").mean(),
            same_passed_on_min=pl.col("passed_on_s").mean() / 60,
        )
    )
    return (
        at.group_by("hour")
        .agg(_measures())
        .join(matched, on="hour", how="left")
        .sort("hour")
        .to_dicts()
    )


def by_position(runs: pl.DataFrame) -> dict[str, list[dict]]:
    at = runs.filter(pl.col("delay_s") == REFERENCE_S).with_columns(
        third=pl.when(pl.col("position") < 1 / 3)
        .then(pl.lit("start"))
        .when(pl.col("position") < 2 / 3)
        .then(pl.lit("middle"))
        .otherwise(pl.lit("end"))
    )
    thirds = at.group_by("mode", "third").agg(_measures()).sort("mode", "third").to_dicts()
    # Where trips start is not where they pass through. Comparing early and late
    # holds at one and the same station takes the place out of it.
    stations = (
        at.filter(pl.col("third") != "middle")
        .group_by("mode", "station_id", "third")
        .agg(cases=pl.len(), trips_hit=pl.col("trips_hit").mean())
        .filter(pl.col("cases") >= MIN_CASES)
    )
    paired = (
        stations.filter(pl.col("third") == "start")
        .join(stations.filter(pl.col("third") == "end"), on=["mode", "station_id"])
        .group_by("mode")
        .agg(
            stations=pl.len(),
            start_trips_hit=pl.col("trips_hit").mean(),
            end_trips_hit=pl.col("trips_hit_right").mean(),
        )
        .sort("mode")
        .to_dicts()
    )
    return {"thirds": thirds, "same_station": paired}


def by_duration(runs: pl.DataFrame) -> list[dict]:
    """Per deep hour, the delays in order, with what each further minute adds."""
    deep = runs.filter(pl.col("delay_s") > max(DELAYS_S))["hour"].unique()
    rows = (
        runs.filter(pl.col("hour").is_in(deep.implode()))
        .group_by("hour", "delay_s")
        .agg(_measures())
        .sort("hour", "delay_s")
    )
    return rows.with_columns(
        passed_on_per_minute_held=pl.col("passed_on_min") / (pl.col("delay_s") / 60),
        further_passed_on_per_minute=pl.col("passed_on_min").diff().over("hour")
        / (pl.col("delay_s").diff().over("hour") / 60),
    ).to_dicts()


def by_station(runs: pl.DataFrame, stations: pl.DataFrame) -> pl.DataFrame:
    """One row per hour and station at the reference delay.

    `source_*` is what a hold there does to others; `sink_*` is the lateness
    that lands there from holds anywhere. `departures` is the station's traffic
    in the hour.
    """
    source = (
        runs.filter(pl.col("delay_s") == REFERENCE_S)
        .group_by("hour", "station_id")
        .agg(
            departures=pl.len(),
            source_trips_hit=pl.col("trips_hit").mean(),
            source_passed_on_min=pl.col("passed_on_s").mean() / 60,
        )
    )
    sink = stations.filter(pl.col("delay_s") == REFERENCE_S).select(
        "hour", "station_id", sink_late_min=pl.col("lateness_s") / 60
    )
    return (
        source.join(sink, on=["hour", "station_id"], how="left")
        .with_columns(pl.col("sink_late_min").fill_null(0.0))
        .with_columns(sink_late_min_per_departure=pl.col("sink_late_min") / pl.col("departures"))
        .sort("hour", "station_id")
    )


def rankings(places: pl.DataFrame, hour: int, count: int = 10) -> dict[str, list[dict]]:
    """The leading stations of one hour, by each measure on its own."""
    busy_enough = places.filter((pl.col("hour") == hour) & (pl.col("departures") >= MIN_CASES))
    return {
        measure: busy_enough.sort([measure, "station_id"], descending=[True, False])
        .head(count)
        .select("station_name", "departures", measure)
        .to_dicts()
        for measure in ("source_passed_on_min", "sink_late_min", "sink_late_min_per_departure")
    }


def run_day(
    city: City,
    date: dt.date,
    hours: list[int],
    deep_hours: list[int],
    workers: int,
    assumptions: Assumptions,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    silver = silver_root() / "latest"
    all_runs: list[pl.DataFrame] = []
    all_stations: list[pl.DataFrame] = []
    for hour in hours:
        peak = load_peak(silver, date, hour, assumptions, boundary=city.boundary)
        delays = [*DELAYS_S, *(LONG_DELAYS_S if hour in deep_hours else ())]
        runs, stations = sweep(peak, delays, workers)
        log.info("%02d:00: %d cases", hour, runs.height)
        all_runs.append(runs.with_columns(hour=pl.lit(hour)))
        all_stations.append(stations.with_columns(hour=pl.lit(hour)))
    return pl.concat(all_runs), pl.concat(all_stations)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.cascade_experiments")
    parser.add_argument("--date", type=dt.date.fromisoformat, required=True, help="yyyy-mm-dd")
    parser.add_argument("--city", default="zurich", help="a city id from cities.toml")
    parser.add_argument("--hour", type=int, action="append", dest="hours", help="repeatable")
    parser.add_argument("--deep-hour", type=int, action="append", dest="deep_hours")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    hours = args.hours or list(HOURS)
    deep_hours = [h for h in args.deep_hours or DEEP_HOURS if h in hours]
    assumptions = Assumptions()
    city = get_city(args.city)
    runs, stations = run_day(city, args.date, hours, deep_hours, args.workers, assumptions)

    silver = silver_root() / "latest"
    names = pl.read_parquet(silver / "stations.parquet").select("station_id", "station_name")
    places = by_station(runs, stations).join(names, on="station_id")
    out = cascade_root(city.id) / silver.resolve().name / f"{args.date}-experiments"
    out.mkdir(parents=True, exist_ok=True)
    runs.write_parquet(out / "runs.parquet")
    places.write_parquet(out / "stations.parquet")
    results = {
        "city": city.id,
        "snapshot": silver.resolve().name,
        "date": str(args.date),
        "assumptions": asdict(assumptions),
        "cases": runs.height,
        "cases_by_hour": dict(Counter(runs["hour"].to_list())),
        "time": by_hour(runs),
        "position": by_position(runs),
        "duration": by_duration(runs),
        "places": {str(hour): rankings(places, hour) for hour in deep_hours},
    }
    (out / "experiments.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"{runs.height} cases, written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
