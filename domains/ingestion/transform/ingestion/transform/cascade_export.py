"""The delay page's files, written next to the rest of the browser export.

The page holds a trip and simulates the cascade itself, so it needs the calls of
one whole service day; the profiles it shows come from
`cascade_experiments.py`. The day is that of the latest experiments run for the
snapshot. Written:

* `delay_calls.parquet`: every call, in order of trip and stop;
* `delay_trips.parquet` and `delay_stations.parquet`: what the calls refer to;
* `delay.json`: the day, the assumptions and the profiles.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import polars as pl

from .cascade import Assumptions
from .cascade_experiments import DEEP_HOURS, MIN_CASES, REFERENCE_S
from .cascade_sweep import Peak, load_calls
from .city import Boundary

# The hours the page offers a profile of places for.
PLACE_HOURS = (7, 11, 17, 20)

FILES = ("delay_calls.parquet", "delay_trips.parquet", "delay_stations.parquet", "delay.json")


def latest_experiments(cascade: Path, version: str) -> Path | None:
    found = sorted((cascade / version).glob("*-experiments/experiments.json"))
    return found[-1].parent if found else None


def _tables(
    peak: Peak, stations: pl.DataFrame, boundary: Boundary
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Calls, trips and stations, numbered from zero so the browser can index by them."""
    used = (
        stations.filter(pl.col("station_id").is_in(list(set(peak.station))))
        .sort("station_id")
        .with_row_index("station")
    )
    number = dict(zip(used["station_id"], used["station"], strict=True))
    calls = peak.calls.select(
        pl.col("trip").cast(pl.Int32),
        pl.Series("station", [number[s] for s in peak.station], dtype=pl.Int32),
        pl.col("platform").cast(pl.Int32),
        pl.col("lane").cast(pl.Int32),
        pl.col("arrival_secs").cast(pl.Int32).alias("arrival"),
        pl.col("departure_secs").cast(pl.Int32).alias("departure"),
    )
    trips = pl.DataFrame(
        {
            "line": peak.line,
            "mode": peak.mode,
            "headsign": peak.headsign,
            "next_trip": [peak.blocks.get(i, -1) for i in range(len(peak.trip_id))],
        },
        schema={
            "line": pl.String,
            "mode": pl.String,
            "headsign": pl.String,
            "next_trip": pl.Int32,
        },
    )
    named = used.select(
        pl.col("station_name").alias("name"),
        pl.col("station_lon").alias("lon"),
        pl.col("station_lat").alias("lat"),
        boundary.contains("station_lat", "station_lon").alias("inside"),
        "station_id",
    )
    return calls, trips, named


def _profiles(experiments: Path, station_ids: list[str]) -> dict[str, object]:
    results = json.loads((experiments / "experiments.json").read_text())
    places = pl.read_parquet(experiments / "stations.parquet")
    number = {station: i for i, station in enumerate(station_ids)}
    by_hour: dict[str, list[list[float]]] = {}
    for hour in PLACE_HOURS:
        of_hour = places.filter(pl.col("hour") == hour)
        total = float(of_hour["sink_late_min"].sum())
        # `[station, departures, passed on per hold, share of lateness landing,
        # lateness landing per departure]`
        by_hour[str(hour)] = [
            [
                number[row["station_id"]],
                row["departures"],
                round(row["source_passed_on_min"], 2),
                round(row["sink_late_min"] / total, 5) if total else 0.0,
                round(row["sink_late_min_per_departure"], 2),
            ]
            for row in of_hour.filter(pl.col("departures") >= MIN_CASES)
            .sort("station_id")
            .iter_rows(named=True)
            if row["station_id"] in number
        ]
    deep = DEEP_HOURS[0]
    return {
        "cases": results["cases"],
        "duration_hour": deep,
        "reference_s": REFERENCE_S,
        "duration": [
            {k: row[k] for k in ("delay_s", "passed_on_min", "trips_hit", "share_reaching_nobody")}
            for row in results["duration"]
            if row["hour"] == deep
        ],
        "position": {
            row["third"]: row["trips_hit"]
            for row in results["position"]["thirds"]
            if row["mode"] == "tram"
        },
        "time": [[row["hour"], row["trips_hit"]] for row in results["time"]],
        "places": by_hour,
    }


def export_delays(out: Path, silver: Path, experiments: Path, boundary: Boundary) -> str:
    """Writes the delay page's files and returns the day they are of."""
    results = json.loads((experiments / "experiments.json").read_text())
    date = dt.date.fromisoformat(results["date"])
    assumptions = Assumptions(**results["assumptions"])
    peak = load_calls(silver, date, assumptions=assumptions, boundary=boundary)
    calls, trips, stations = _tables(peak, pl.read_parquet(silver / "stations.parquet"), boundary)

    out.mkdir(parents=True, exist_ok=True)
    calls.write_parquet(out / "delay_calls.parquet", compression="zstd", compression_level=19)
    trips.write_parquet(out / "delay_trips.parquet", compression="zstd", compression_level=19)
    stations.drop("station_id").write_parquet(out / "delay_stations.parquet")
    data = {
        "date": str(date),
        "assumptions": results["assumptions"],
        "profiles": _profiles(experiments, stations["station_id"].to_list()),
    }
    (out / "delay.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")
    return str(date)
