"""Delay every trip at every stop of a peak hour, and see what spreads where.

`python -m ingestion.transform.cascade_sweep --city zurich --date 2026-12-16` reads the latest
static Silver snapshot, holds each trip that leaves a stop inside the city in
the chosen hour, once per delay size, and writes three tables:

* `runs.parquet`: one row per trip, stop and delay: what it did to others;
* `stations.parquet`: per delay and station, the lateness others arrived with
  there and the time they lost waiting there;
* `summary.json`: the settings and the headline figures.

The rules of the simulation are in `cascade.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import multiprocessing
import os
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

import polars as pl

from .cascade import (
    NO_LANE,
    NO_PLATFORM,
    Assumptions,
    Call,
    Timetable,
    most_at_once,
)
from .city import Boundary, get_city
from .geometry import haversine_m
from .partitions import read_buckets
from .silver_paths import cascade_root, silver_root

log = logging.getLogger(__name__)

# Running on rails, these cannot pass each other on a stretch whatever the line.
# Buses can, except that a line keeps its own order.
RAIL_BOUND = ("tram", "rail", "funicular")
# Timetable read either side of the peak hour, so that delays can play out.
BEFORE_S = 3600
AFTER_S = 4 * 3600
# Lateness below this is within the precision of a timetable kept in minutes.
NOTICEABLE_S = 60
# Stations this close to an area's busiest one belong to it.
AREA_RADIUS_M = 500


@dataclass
class Peak:
    """The calls of one service day around one hour, ready to simulate."""

    timetable: Timetable
    # Parallel to the calls.
    station: list[str]
    # Parallel to the trips.
    trip_id: list[str]
    line: list[str]
    mode: list[str]
    headsign: list[str]
    # How far along its trip each call is, from 0 at the first stop to 1 at the last.
    position: list[float]
    # Calls a trip can be held at.
    holdable: list[int]
    end: int
    # What the timetable was built from, one row per call, and its blocks.
    calls: pl.DataFrame
    blocks: dict[int, int]


def load_peak(
    silver: Path,
    date: dt.date,
    hour: int,
    assumptions: Assumptions | None = None,
    *,
    boundary: Boundary,
) -> Peak:
    """The calls around one hour; trips can be held where they leave in that hour."""
    start, end = hour * 3600 - BEFORE_S, (hour + 1) * 3600 + AFTER_S
    peak = load_calls(silver, date, start, end, assumptions, boundary=boundary)
    peak.holdable = [
        i for i in peak.holdable if hour * 3600 <= peak.timetable.departure[i] < (hour + 1) * 3600
    ]
    return peak


def load_calls(
    silver: Path,
    date: dt.date,
    start: int = 0,
    end: int = 2**31 - 1,
    assumptions: Assumptions | None = None,
    *,
    boundary: Boundary,
) -> Peak:
    """The calls of a service day from `start` to `end`, in seconds; by default
    the whole day. The trips are those that call at a stop inside `boundary`."""

    day_rows: pl.DataFrame | None = None

    def scan(name: str) -> pl.LazyFrame:
        if name == "stop_times":
            assert day_rows is not None, "the day's calls are read first"
            return day_rows.lazy()
        if name == "service_days":
            return pl.scan_parquet(silver / "service_days" / "part=*.parquet")
        frame = pl.scan_parquet(silver / f"{name}.parquet")
        if name == "stops":
            # Silver has no region: the city's boundary is applied here, on read.
            frame = frame.with_columns(
                pl.when(boundary.contains("stop_lat", "stop_lon"))
                .then(pl.lit("inside"))
                .otherwise(pl.lit("outside"))
                .alias("geographic_scope")
            )
        return frame

    # `stop_times` is the whole country's, so it is read a bucket at a time and only the calls
    # of the trips that run on the day and call at a stop inside the boundary are kept.
    services = scan("service_days").filter(pl.col("date") == date).select("service_id")
    day_trips = (
        scan("trips").join(services, on="service_id", how="semi").select("trip_id").collect()
    )
    inside_stops = (
        scan("stops").filter(pl.col("geographic_scope") == "inside").select("stop_id").collect()
    )
    kept: list[pl.DataFrame] = []
    for bucket in read_buckets(silver):
        rows = bucket.join(day_trips, on="trip_id", how="semi")
        city = rows.join(inside_stops, on="stop_id", how="semi").select("trip_id").unique()
        kept.append(
            rows.join(city, on="trip_id", how="semi").select(
                "trip_id", "stop_id", "stop_sequence", "arrival_secs", "departure_secs"
            )
        )
    day_rows = pl.concat(kept)
    trips = (
        scan("trips")
        .join(day_rows.select("trip_id").unique().lazy(), on="trip_id", how="semi")
        .join(scan("routes"), on="route_id")
        .select("trip_id", "block_id", "trip_headsign", "mode", "line_key", "route_short_name")
    )
    # Of the whole trip, which may reach beyond the hours read.
    spans = (
        scan("stop_times")
        .join(trips.select("trip_id"), on="trip_id", how="semi")
        .group_by("trip_id")
        .agg(first=pl.col("stop_sequence").min(), last=pl.col("stop_sequence").max())
    )
    calls = (
        scan("stop_times")
        .filter((pl.col("departure_secs") >= start) & (pl.col("arrival_secs") < end))
        .select("trip_id", "stop_id", "stop_sequence", "arrival_secs", "departure_secs")
        .join(trips, on="trip_id")
        .join(
            scan("stops").select("stop_id", "station_id", "geographic_scope"),
            on="stop_id",
        )
        .join(spans, on="trip_id")
        .sort("trip_id", "stop_sequence")
        .collect(engine="streaming")
    )
    if calls.is_empty():
        raise ValueError(f"no trips run in those hours on {date:%d/%m/%Y}")

    previous = pl.col("stop_id").shift(1).over("trip_id")
    previous_inside = pl.col("geographic_scope").shift(1).over("trip_id") == "inside"
    inside = pl.col("geographic_scope") == "inside"
    group = pl.when(pl.col("mode").is_in(RAIL_BOUND)).then("mode").otherwise("line_key")
    calls = calls.with_columns(
        trip=pl.col("trip_id").rle_id(),
        platform=pl.when(inside).then(pl.col("stop_id").rank("dense")).otherwise(NO_PLATFORM),
        lane=pl.when(inside & previous_inside).then(
            pl.concat_str([group, previous, pl.col("stop_id")], separator=">")
        ),
    ).with_columns(
        lane=pl.when(pl.col("lane").is_not_null())
        .then(pl.col("lane").rank("dense").cast(pl.Int64))
        .otherwise(NO_LANE)
    )

    per_trip = calls.group_by("trip", maintain_order=True).first()
    # One vehicle runs the trips of a block in order of departure.
    blocks = {
        row["trip"]: row["next"]
        for row in per_trip.filter(pl.col("block_id").is_not_null())
        .sort("departure_secs", "trip")
        .with_columns(next=pl.col("trip").shift(-1).over("block_id"))
        .filter(pl.col("next").is_not_null())
        .iter_rows(named=True)
    }
    # What a platform takes is read from the whole day, so that it is the same
    # whichever hour is looked at.
    whole_day = (
        scan("stop_times")
        .join(trips.select("trip_id"), on="trip_id", how="semi")
        .join(
            calls.lazy().filter(inside).select("stop_id", "platform").unique(),
            on="stop_id",
        )
        .select("platform", "arrival_secs", "departure_secs")
        .sort("platform", "arrival_secs", "departure_secs")
        .collect(engine="streaming")
    )
    assumptions = assumptions or Assumptions()
    capacity = {
        platform: most_at_once(
            stays.select("arrival_secs", "departure_secs").iter_rows(), assumptions
        )
        for (platform,), stays in whole_day.group_by("platform", maintain_order=True)
    }
    timetable = Timetable(
        [
            Call(*row)
            for row in calls.select(
                "trip", "platform", "arrival_secs", "departure_secs", "lane"
            ).iter_rows()
        ],
        blocks=blocks,
        assumptions=assumptions,
        capacity=capacity,
    )
    holdable = (
        calls.with_row_index("call")
        # Holding a vehicle where its trip ends delays nobody's journey.
        .filter(inside & (pl.col("trip_id") == pl.col("trip_id").shift(-1)))["call"]
        .to_list()
    )
    return Peak(
        timetable=timetable,
        station=calls["station_id"].to_list(),
        trip_id=per_trip["trip_id"].to_list(),
        line=per_trip["route_short_name"].to_list(),
        mode=per_trip["mode"].to_list(),
        headsign=per_trip["trip_headsign"].to_list(),
        position=calls.select(
            (pl.col("stop_sequence") - pl.col("first"))
            / (pl.col("last") - pl.col("first")).clip(lower_bound=1)
        )
        .to_series()
        .to_list(),
        holdable=holdable,
        end=end,
        calls=calls,
        blocks=blocks,
    )


RunRow = dict[str, object]
StationTotals = dict[tuple[int, str], list[float]]


def run_one(peak: Peak, held: int, delay_s: int) -> tuple[RunRow, dict[str, list[float]]]:
    """One hold. Returns what it did to other trips, and per station
    `[lateness arrived with, time lost waiting there, delayed calls]`."""
    table = peak.timetable
    own_trip = table.trip[held]
    worst: dict[int, int] = {}
    stations: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    waited = queued = own_end = own_last = 0
    unfinished = False
    for entry in table.simulate(held, delay_s):
        i = entry.call
        trip = table.trip[i]
        lateness = max(entry.arrival - table.arrival[i], 0)
        unfinished |= entry.arrival >= peak.end
        if trip == own_trip:
            if i >= own_last:
                own_last, own_end = i, max(entry.departure - table.departure[i], 0)
            continue
        if lateness == 0 and entry.departure == table.departure[i]:
            continue
        worst[trip] = max(worst.get(trip, 0), lateness, entry.departure - table.departure[i])
        waited += entry.waited
        queued += entry.queued
        totals = stations[peak.station[i]]
        if lateness >= NOTICEABLE_S:
            totals[0] += lateness
            totals[2] += 1
        totals[1] += entry.waited + entry.queued
    hit = [lateness for lateness in worst.values() if lateness >= NOTICEABLE_S]
    row: RunRow = {
        "call": held,
        "trip_id": peak.trip_id[own_trip],
        "line": peak.line[own_trip],
        "mode": peak.mode[own_trip],
        "headsign": peak.headsign[own_trip],
        "station_id": peak.station[held],
        "scheduled_departure": table.departure[held],
        "position": peak.position[held],
        "delay_s": delay_s,
        "trips_hit": len(hit),
        "passed_on_s": sum(hit),
        "platform_wait_s": waited,
        "queued_s": queued,
        "own_delay_at_end_s": own_end,
        "unfinished": unfinished,
    }
    return row, dict(stations)


_PEAK: Peak | None = None


def _take(peak: Peak) -> None:
    global _PEAK
    _PEAK = peak


def _run_batch(batch: list[tuple[int, int]]) -> tuple[list[RunRow], StationTotals]:
    assert _PEAK is not None
    rows: list[RunRow] = []
    totals: StationTotals = defaultdict(lambda: [0.0, 0.0, 0.0])
    for held, delay_s in batch:
        row, stations = run_one(_PEAK, held, delay_s)
        rows.append(row)
        for station, values in stations.items():
            into = totals[(delay_s, station)]
            for k, value in enumerate(values):
                into[k] += value
    return rows, dict(totals)


def sweep(peak: Peak, delays_s: list[int], workers: int = 1) -> tuple[pl.DataFrame, pl.DataFrame]:
    jobs = [(held, delay_s) for delay_s in delays_s for held in peak.holdable]
    batches = [jobs[i : i + 500] for i in range(0, len(jobs), 500)]
    if workers > 1:
        # Spawned: forking a process in which Polars has threads can deadlock.
        context = multiprocessing.get_context("spawn")
        with context.Pool(workers, initializer=_take, initargs=(peak,)) as pool:
            results = pool.map(_run_batch, batches)
    else:
        _take(peak)
        results = [_run_batch(batch) for batch in batches]

    totals: StationTotals = defaultdict(lambda: [0.0, 0.0, 0.0])
    for _, part in results:
        for key, values in part.items():
            for k, value in enumerate(values):
                totals[key][k] += value
    runs = pl.DataFrame([row for rows, _ in results for row in rows], infer_schema_length=None)
    stations = pl.DataFrame(
        [
            {
                "delay_s": delay_s,
                "station_id": station,
                "lateness_s": values[0],
                "waiting_s": values[1],
                "late_calls": int(values[2]),
            }
            for (delay_s, station), values in sorted(totals.items())
        ],
        schema={
            "delay_s": pl.Int64,
            "station_id": pl.String,
            "lateness_s": pl.Float64,
            "waiting_s": pl.Float64,
            "late_calls": pl.Int64,
        },
    )
    return runs, stations


def areas(stations: pl.DataFrame, delay_s: int, count: int = 10) -> list[dict[str, object]]:
    """The parts of the region where others ran latest, for one delay size.

    The worst station starts an area and takes in the stations around it, then
    the worst one left starts the next. Areas do not chain into one another, as
    they would in a dense centre if neighbours were simply merged.
    """
    rows = stations.filter(
        (pl.col("delay_s") == delay_s) & (pl.col("geographic_scope") == "inside")
    ).sort(["lateness_s", "station_id"], descending=[True, False])
    total = float(rows["lateness_s"].sum())
    found: list[dict[str, object]] = []
    while rows.height:
        anchor = rows.row(0, named=True)
        apart = haversine_m(
            pl.lit(anchor["station_lat"]),
            pl.lit(anchor["station_lon"]),
            pl.col("station_lat"),
            pl.col("station_lon"),
        )
        near = rows.filter(apart <= AREA_RADIUS_M)
        rows = rows.filter(apart > AREA_RADIUS_M)
        lateness = float(near["lateness_s"].sum())
        found.append(
            {
                "around": anchor["station_name"],
                "stations": near.height,
                "lateness_s": lateness,
                "share": lateness / total if total else 0.0,
            }
        )
    return pl.DataFrame(found).sort("lateness_s", descending=True).head(count).to_dicts()


def summarise(runs: pl.DataFrame) -> list[dict[str, object]]:
    return (
        runs.group_by("delay_s")
        .agg(
            runs=pl.len(),
            share_reaching_nobody=(pl.col("trips_hit") == 0).mean(),
            mean_trips_hit=pl.col("trips_hit").mean(),
            p90_trips_hit=pl.col("trips_hit").quantile(0.9),
            max_trips_hit=pl.col("trips_hit").max(),
            mean_passed_on_s=pl.col("passed_on_s").mean(),
            platform_wait_share=pl.col("platform_wait_s").sum()
            / (pl.col("platform_wait_s").sum() + pl.col("queued_s").sum()),
            mean_own_delay_at_end_s=pl.col("own_delay_at_end_s").mean(),
            unfinished=pl.col("unfinished").sum(),
        )
        .sort("delay_s")
        .to_dicts()
    )


def main(argv: list[str] | None = None) -> int:
    defaults = Assumptions()
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.cascade_sweep")
    parser.add_argument("--date", type=dt.date.fromisoformat, required=True, help="yyyy-mm-dd")
    parser.add_argument("--hour", type=int, default=7, help="peak hour starting at (default: 7)")
    parser.add_argument(
        "--delay",
        type=int,
        action="append",
        dest="delays",
        metavar="SECONDS",
        help="delay to inject (repeatable; default: 180, 300 and 480)",
    )
    parser.add_argument("--city", default="zurich", help="a city id from cities.toml")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--name", default="central", help="name of this set of assumptions")
    for field, value in asdict(defaults).items():
        parser.add_argument(f"--{field.removesuffix('_s').replace('_', '-')}", type=int,
                            dest=field, default=value, metavar="SECONDS")  # fmt: skip
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    silver = silver_root() / "latest"
    assumptions = Assumptions(**{field: getattr(args, field) for field in asdict(defaults)})
    city = get_city(args.city)
    peak = load_peak(silver, args.date, args.hour, assumptions, boundary=city.boundary)
    delays = args.delays or [180, 300, 480]
    log.info("%d calls, holding at %d of them", len(peak.timetable), len(peak.holdable))
    runs, stations = sweep(peak, delays, args.workers)

    names = (
        pl.read_parquet(silver / "stations.parquet")
        .select("station_id", "station_name", "station_lat", "station_lon")
        .with_columns(
            pl.when(city.boundary.contains("station_lat", "station_lon"))
            .then(pl.lit("inside"))
            .otherwise(pl.lit("outside"))
            .alias("geographic_scope")
        )
    )
    out = cascade_root(city.id) / silver.resolve().name / f"{args.date}-{args.hour:02d}-{args.name}"
    out.mkdir(parents=True, exist_ok=True)
    runs.join(names.select("station_id", "station_name"), on="station_id").write_parquet(
        out / "runs.parquet"
    )
    stations = stations.join(names, on="station_id")
    stations.write_parquet(out / "stations.parquet")
    summary = {
        "city": city.id,
        "snapshot": silver.resolve().name,
        "date": str(args.date),
        "hour": args.hour,
        "assumptions": asdict(assumptions),
        "delays": summarise(runs),
        "areas": {str(delay_s): areas(stations, delay_s) for delay_s in delays},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
