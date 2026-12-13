"""Reads the Silver static timetables (ADR 0015). The only module that knows
where they are and what their files look like."""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import polars as pl

CONTRACT_VERSION = "3"

LineKey = tuple[str, str, str]
"""Mode, line number, operator id."""


def silver_root() -> Path:
    """Same override as the transform that writes these files."""
    configured = os.environ.get("GTFS_S_SILVER_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "data" / "silver" / "static"


@dataclass(frozen=True)
class Timetable:
    """One transformed snapshot of the published feed."""

    version: str
    path: Path
    first_date: dt.date
    last_date: dt.date
    # A re-run of the transform rewrites a version in place; this keeps caches honest.
    stamp: int


@dataclass(frozen=True)
class Run:
    """One trip, described by what a passenger sees and not by its `trip_id`,
    which the feed does not keep stable between publications."""

    stations: tuple[str, ...]
    departures: tuple[int, ...]


@dataclass(frozen=True)
class Trip:
    """One trip with its times at every call, in seconds from the service-day start."""

    line: LineKey
    headsign: str
    stations: tuple[str, ...]
    arrivals: tuple[int, ...]
    departures: tuple[int, ...]


@dataclass(frozen=True)
class Station:
    name: str
    lon: float | None
    lat: float | None


def timetables() -> list[Timetable]:
    """Every readable snapshot, newest first."""
    root = silver_root()
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.iterdir(), reverse=True):
        contract = path / "contract.json"
        if path.is_symlink() or path.name.startswith(".") or not contract.is_file():
            continue
        if json.loads(contract.read_text()).get("contract_version") != CONTRACT_VERSION:
            continue
        stamp = contract.stat().st_mtime_ns
        first, last = _coverage(path, stamp)
        found.append(Timetable(path.name, path, first, last, stamp))
    return found


@lru_cache(maxsize=32)
def _coverage(path: Path, stamp: int) -> tuple[dt.date, dt.date]:
    bounds = (
        pl.scan_parquet(path / "service_days.parquet")
        .select(first=pl.col("date").min(), last=pl.col("date").max())
        .collect()
    )
    return bounds.item(0, "first"), bounds.item(0, "last")


def _calls(timetable: Timetable, date: dt.date) -> pl.DataFrame:
    """One row per trip running on `date`, with its calls in order."""

    def scan(name: str) -> pl.LazyFrame:
        return pl.scan_parquet(timetable.path / f"{name}.parquet")

    services = scan("service_days").filter(pl.col("date") == date).select("service_id")
    routes = scan("routes").select(
        "route_id",
        "mode",
        pl.coalesce("route_short_name", "route_long_name", "route_id").alias("line"),
        pl.col("agency_id").fill_null(""),
    )
    trips = (
        scan("trips")
        .join(services, on="service_id", how="semi")
        .join(routes, on="route_id")
        .select("trip_id", "mode", "line", "agency_id", pl.col("trip_headsign").fill_null(""))
    )
    calls = (
        scan("stop_times")
        .join(trips.select("trip_id"), on="trip_id", how="semi")
        .join(scan("stops").select("stop_id", "station_id"), on="stop_id")
        .filter(pl.col("station_id").is_not_null())
        .sort("trip_id", "stop_sequence")
        .group_by("trip_id", maintain_order=True)
        .agg(
            "station_id",
            pl.coalesce("arrival_secs", "departure_secs").fill_null(-1).alias("arrivals"),
            pl.coalesce("departure_secs", "arrival_secs").fill_null(-1).alias("departures"),
        )
    )
    # A fixed order: the same query must give the same bytes (ADR 0020).
    return trips.join(calls, on="trip_id").sort("trip_id").collect()


@lru_cache(maxsize=12)
def day_runs(timetable: Timetable, date: dt.date) -> dict[LineKey, list[Run]]:
    """The trips of every line that runs on `date`."""
    runs: dict[LineKey, list[Run]] = {}
    for _, mode, line, agency, _, stations, _, departures in _calls(timetable, date).iter_rows():
        runs.setdefault((mode, line, agency), []).append(Run(tuple(stations), tuple(departures)))
    return runs


@lru_cache(maxsize=4)
def day_trips(timetable: Timetable, date: dt.date) -> list[Trip]:
    """Every trip that runs on `date`, without any call that has no time."""
    trips = []
    for _, mode, line, agency, headsign, stations, arrivals, departures in _calls(
        timetable, date
    ).iter_rows():
        timed = [c for c in zip(stations, arrivals, departures, strict=True) if c[1] >= 0]
        if timed:
            stations, arrivals, departures = zip(*timed, strict=True)
            trips.append(Trip((mode, line, agency), headsign, stations, arrivals, departures))
    return trips


def stations(timetable: Timetable, ids: set[str]) -> dict[str, Station]:
    rows = (
        pl.scan_parquet(timetable.path / "stations.parquet")
        .filter(pl.col("station_id").is_in(list(ids)))
        .select("station_id", "station_name", "station_lon", "station_lat")
        .collect()
        .iter_rows()
    )
    return {sid: Station(name or "Unnamed station", lon, lat) for sid, name, lon, lat in rows}


def operators(timetable: Timetable) -> dict[str, str]:
    path = timetable.path / "agencies.parquet"
    if not path.is_file():
        return {}
    rows = pl.read_parquet(path, columns=["agency_id", "agency_name"]).iter_rows()
    return {agency: name for agency, name in rows if name}
