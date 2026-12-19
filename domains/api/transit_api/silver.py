"""Reads the Silver static timetables (ADR 0015) and the city views over them (ADR 0023). The
only module that knows where they are and what their files look like.

A city's day is the trips of the journey patterns that call at one of its inside stations, read
through `trip_times` and `pattern_stops`; the national `stop_times` is never read."""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import polars as pl

CONTRACT_VERSION = "4"
DEFAULT_SOURCE_ID = "ch-opentransportdata"

LineKey = tuple[str, str, str]
"""Mode, line number, operator id."""


def _source_root() -> Path:
    source = os.environ.get("GTFS_S_SOURCE_ID", DEFAULT_SOURCE_ID)
    return Path(__file__).resolve().parents[3] / "data" / "silver" / source


def silver_root() -> Path:
    """Same override as the transform that writes these files."""
    configured = os.environ.get("GTFS_S_SILVER_DIR")
    if configured:
        return Path(configured)
    return _source_root() / "static"


def access_root() -> Path:
    """The routing engine's inputs and results, a folder for each snapshot; same override as the
    transform that writes them."""
    configured = os.environ.get("GTFS_S_SILVER_ACCESS_DIR")
    if configured:
        return Path(configured)
    return _source_root() / "access"


def export_root() -> Path:
    """Where the transform's `export_web` wrote the files the map pages read, a folder for each
    city and `cities.json`."""
    configured = os.environ.get("GTFS_S_WEB_DATA_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "web" / "static" / "data"


def city_root() -> Path:
    """The directory that holds a folder for each city's views, as the transform writes them."""
    configured = os.environ.get("GTFS_S_SILVER_CITY_DIR")
    if configured:
        return Path(configured)
    return _source_root() / "city"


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
        pl.scan_parquet(path / "service_days" / "part=*.parquet")
        .select(first=pl.col("date").min(), last=pl.col("date").max())
        .collect()
    )
    return bounds.item(0, "first"), bounds.item(0, "last")


def cities(timetable: Timetable) -> list[str]:
    """The cities with a view of this timetable."""
    root = city_root()
    if not root.is_dir():
        return []
    return sorted(
        path.name
        for path in root.iterdir()
        if path.is_dir() and (path / timetable.version / "nodes.parquet").is_file()
    )


@lru_cache(maxsize=64)
def _inside(directory: Path, stamp: int) -> frozenset[str]:
    nodes = pl.read_parquet(directory / "nodes.parquet", columns=["station_id", "relation"])
    return frozenset(nodes.filter(pl.col("relation") == "inside")["station_id"])


def inside_stations(timetable: Timetable, city: str) -> frozenset[str] | None:
    """The stations inside `city`, or `None` where it has no view of this timetable."""
    directory = city_root() / city / timetable.version
    nodes = directory / "nodes.parquet"
    if "/" in city or city.startswith(".") or not nodes.is_file():
        return None
    return _inside(directory, nodes.stat().st_mtime_ns)


def _calls(timetable: Timetable, date: dt.date, inside: frozenset[str]) -> pl.DataFrame:
    """One row per trip running on `date` that calls inside the city, with its calls in order."""

    def scan(name: str) -> pl.LazyFrame:
        return pl.scan_parquet(timetable.path / f"{name}.parquet")

    services = (
        pl.scan_parquet(timetable.path / "service_days" / "part=*.parquet")
        .filter(pl.col("date") == date)
        .select("service_id")
    )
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
    stops = scan("stops").select("stop_id", "station_id").filter(pl.col("station_id").is_not_null())
    pattern_stops = scan("pattern_stops").join(stops, on="stop_id")
    regional = (
        pattern_stops.filter(pl.col("station_id").is_in(list(inside)))
        .select("pattern_key")
        .unique()
    )
    times = (
        pl.scan_parquet(timetable.path / "trip_times" / "bucket=*.parquet")
        .join(regional, on="pattern_key", how="semi")
        .join(trips.select("trip_id"), on="trip_id", how="semi")
        .with_columns(position=pl.int_ranges(pl.col("arrival_secs").list.len(), dtype=pl.Int32))
        .explode("position", "arrival_secs", "departure_secs")
    )
    calls = (
        times.join(pattern_stops, on=["pattern_key", "position"])
        .sort("trip_id", "position")
        .group_by("trip_id", maintain_order=True)
        .agg(
            "station_id",
            pl.coalesce("arrival_secs", "departure_secs").fill_null(-1).alias("arrivals"),
            pl.coalesce("departure_secs", "arrival_secs").fill_null(-1).alias("departures"),
        )
    )
    # A fixed order: the same query must give the same bytes (ADR 0020).
    return trips.join(calls, on="trip_id").sort("trip_id").collect(engine="streaming")


@lru_cache(maxsize=12)
def day_runs(
    timetable: Timetable, date: dt.date, inside: frozenset[str]
) -> dict[LineKey, list[Run]]:
    """The trips of every line that runs in the city on `date`."""
    runs: dict[LineKey, list[Run]] = {}
    for _, mode, line, agency, _, stations, _, departures in _calls(
        timetable, date, inside
    ).iter_rows():
        runs.setdefault((mode, line, agency), []).append(Run(tuple(stations), tuple(departures)))
    return runs


@lru_cache(maxsize=4)
def day_trips(timetable: Timetable, date: dt.date, inside: frozenset[str]) -> list[Trip]:
    """Every trip that runs in the city on `date`, without any call that has no time."""
    trips = []
    for _, mode, line, agency, headsign, stations, arrivals, departures in _calls(
        timetable, date, inside
    ).iter_rows():
        timed = [c for c in zip(stations, arrivals, departures, strict=True) if c[1] >= 0]
        if timed:
            stations, arrivals, departures = zip(*timed, strict=True)
            trips.append(Trip((mode, line, agency), headsign, stations, arrivals, departures))
    return trips


@lru_cache(maxsize=4)
def day_hops(timetable: Timetable, date: dt.date, inside: frozenset[str]) -> pl.DataFrame:
    """The trips on each link of the city's network on `date`: `source` and `target` station keys,
    `mode` and `trips`. A link is two consecutive stations of a journey pattern, as in the graph.
    Counted per pattern, so no trip is read call by call."""

    def scan(name: str) -> pl.LazyFrame:
        return pl.scan_parquet(timetable.path / f"{name}.parquet")

    services = (
        pl.scan_parquet(timetable.path / "service_days" / "part=*.parquet")
        .filter(pl.col("date") == date)
        .select("service_id")
    )
    trips = (
        scan("trips")
        .join(services, on="service_id", how="semi")
        .join(scan("routes").select("route_id", "mode"), on="route_id")
        .select("trip_id", "mode")
    )
    keyed = (
        scan("stops")
        .select("stop_id", "station_id")
        .join(scan("stations").select("station_id", "station_key"), on="station_id")
    )
    pattern_stops = scan("pattern_stops").join(keyed, on="stop_id")
    regional = (
        pattern_stops.filter(pl.col("station_id").is_in(list(inside)))
        .select("pattern_key")
        .unique()
    )
    runs = (
        pl.scan_parquet(timetable.path / "trip_times" / "bucket=*.parquet")
        .select("trip_id", "pattern_key")
        .join(regional, on="pattern_key", how="semi")
        .join(trips, on="trip_id")
        .group_by("pattern_key", "mode")
        .agg(pl.len().alias("trips"))
    )
    links = (
        pattern_stops.sort("pattern_key", "position")
        .select(
            "pattern_key",
            pl.col("station_key").alias("source"),
            pl.col("station_key").shift(-1).over("pattern_key").alias("target"),
        )
        .filter(pl.col("target").is_not_null() & (pl.col("source") != pl.col("target")))
    )
    return (
        links.join(runs, on="pattern_key")
        .group_by("source", "target", "mode")
        .agg(pl.col("trips").sum())
        .sort("source", "target", "mode")
        .collect(engine="streaming")
    )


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


@dataclass(frozen=True)
class Exported:
    name: str
    region: dict[str, float]
    # Whether the files of the analysis page, and of the delay page, were exported too.
    analysis: bool
    delays: bool


def exported_cities() -> dict[str, Exported]:
    """The cities whose map files were exported, by id, in the order of the export."""
    try:
        listed = json.loads((export_root() / "cities.json").read_text())["cities"]
        return {
            c["id"]: Exported(c["name"], c["region"], c["analysis"], c["delays"]) for c in listed
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {}
