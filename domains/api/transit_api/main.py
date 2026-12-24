"""The HTTP API (ADR 0019). `make dev` serves it on http://127.0.0.1:8000,
with the interactive schema at /docs."""

from __future__ import annotations

import datetime as dt
import re
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import access, silver
from .compare import LineChange, Status, compare_days
from .silver import Run, Timetable
from .vehicles import calendar_day

app = FastAPI(title="Transit Intelligence API")
# The default level, 9, costs a second on a full day of vehicles for little gain.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)


class TimetableInfo(BaseModel):
    version: str
    first_date: dt.date
    last_date: dt.date


class Region(BaseModel):
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float


class CityInfo(BaseModel):
    id: str
    # Set when the city's map files were exported (`export_web`): what the map pages need.
    name: str | None
    region: Region | None
    analysis: bool
    delays: bool
    # The timetables that have a view of this city.
    timetables: list[str]


class Side(BaseModel):
    date: dt.date
    timetable: str
    trips: int


class DaySummary(BaseModel):
    trips: int
    first_departure: int | None
    last_departure: int | None
    off_route: int


class Line(BaseModel):
    id: str
    mode: str
    line: str
    operator: str | None
    status: Status
    old: DaySummary
    new: DaySummary
    runs_removed: int
    runs_added: int
    # All of these index into `Comparison.stations`.
    stations_lost: list[int]
    stations_gained: list[int]
    segments_lost: list[tuple[int, int]]
    segments_gained: list[tuple[int, int]]
    segments_kept: list[tuple[int, int]]


class Link(BaseModel):
    # Station keys, as the exported nodes and edges have them.
    source: int
    target: int
    mode: str
    trips: int


class NetworkDay(BaseModel):
    city: str
    date: dt.date
    timetable: str
    links: list[Link]


class Stop(BaseModel):
    name: str
    lon: float | None
    lat: float | None


class Comparison(BaseModel):
    city: str
    old: Side
    new: Side
    stations: list[Stop]
    lines: list[Line]


@app.get("/api/timetables")
def list_timetables() -> list[TimetableInfo]:
    """Published timetables that can be compared, newest first."""
    return [
        TimetableInfo(version=t.version, first_date=t.first_date, last_date=t.last_date)
        for t in silver.timetables()
    ]


@app.get("/api/cities")
def list_cities() -> list[CityInfo]:
    """The cities that can be asked for, with the timetables each has a view of. Cities with
    exported map files come first, in the order of the export."""
    found: dict[str, list[str]] = {}
    for timetable in silver.timetables():
        for city in silver.cities(timetable):
            found.setdefault(city, []).append(timetable.version)
    exported = silver.exported_cities()
    ordered = [c for c in exported if c in found] + sorted(c for c in found if c not in exported)
    return [
        CityInfo(
            id=city,
            name=exported[city].name if city in exported else None,
            region=Region(**exported[city].region) if city in exported else None,
            analysis=city in exported and exported[city].analysis,
            delays=city in exported and exported[city].delays,
            timetables=found[city],
        )
        for city in ordered
    ]


# What `export_web` writes for a city, and nothing else is served.
MAP_FILES = frozenset(
    {
        "meta.json",
        "nodes.parquet",
        "edges.parquet",
        "weights.parquet",
        "walks.parquet",
        "contexts.parquet",
        "cuts.parquet",
        "delay.json",
        "delay_calls.parquet",
        "delay_trips.parquet",
        "delay_stations.parquet",
    }
)


@app.get("/api/cities/{city}/files/{name}")
def city_file(city: str, name: str) -> FileResponse:
    """One of the map files `export_web` wrote for a city."""
    if city not in silver.exported_cities() or name not in MAP_FILES:
        raise HTTPException(404, f"No file {name} for {city}; run export_web")
    path = silver.export_root() / city / name
    if not path.is_file():
        raise HTTPException(404, f"No file {name} for {city}; run export_web")
    return FileResponse(path)


def _inside(timetable: Timetable, city: str) -> frozenset[str]:
    """The stations inside `city` on this timetable."""
    inside = silver.inside_stations(timetable, city)
    if inside is None:
        if not any(city in silver.cities(t) for t in silver.timetables()):
            raise HTTPException(404, f"No city called {city}")
        raise HTTPException(
            503,
            f"No view of {city} for {timetable.version}; "
            f"run `python -m ingestion.transform.city_view {city} --version {timetable.version}`",
        )
    return inside


def _pick(available: list[Timetable], version: str | None, date: dt.date) -> Timetable:
    """The named publication, or else the newest one that covers the date."""
    if version is not None:
        available = [t for t in available if t.version == version]
        if not available:
            raise HTTPException(404, f"No timetable called {version}")
    for timetable in available:
        if timetable.first_date <= date <= timetable.last_date:
            return timetable
    raise HTTPException(422, f"No timetable covers {date.isoformat()}")


def _summary(runs: list[Run], off_route: int) -> DaySummary:
    departures = [run.departures[0] for run in runs if run.departures and run.departures[0] >= 0]
    return DaySummary(
        trips=len(runs),
        first_departure=min(departures, default=None),
        last_departure=max(departures, default=None),
        off_route=off_route,
    )


@app.get("/api/compare")
def compare(
    city: Annotated[str, Query(description="A city id, as /api/cities lists them")],
    old: Annotated[dt.date, Query(description="The earlier service day")],
    new: Annotated[dt.date, Query(description="The later service day")],
    old_timetable: str | None = None,
    new_timetable: str | None = None,
) -> Comparison:
    """Which lines of a city differ between two service days."""
    available = silver.timetables()
    if not available:
        raise HTTPException(503, "No Silver timetables found; run the transform first")
    a = _pick(available, old_timetable, old)
    b = _pick(available, new_timetable, new)
    changes = compare_days(
        silver.day_runs(a, old, _inside(a, city)), silver.day_runs(b, new, _inside(b, city))
    )

    # Sent once each and referred to by position, which keeps the answer small.
    ids: set[str] = set()
    for change in changes:
        for run in (*change.old_runs, *change.new_runs):
            ids.update(run.stations)
    # The newer publication wins where both describe a station.
    known = silver.stations(a, ids) | silver.stations(b, ids)
    ordered = sorted(known)
    index = {station: i for i, station in enumerate(ordered)}
    operators = silver.operators(a) | silver.operators(b)

    def stations(of: set[str]) -> list[int]:
        return sorted(index[s] for s in of if s in index)

    def segments(of: set[tuple[str, str]]) -> list[tuple[int, int]]:
        return sorted((index[x], index[y]) for x, y in of if x in index and y in index)

    def line(change: LineChange) -> Line:
        operator = change.new_operator or change.old_operator or ""
        return Line(
            id=f"{change.mode}:{change.line}:{change.old_operator}:{change.new_operator}",
            mode=change.mode,
            line=change.line,
            operator=operators.get(operator),
            status=change.status,
            old=_summary(change.old_runs, change.old_off_route),
            new=_summary(change.new_runs, change.new_off_route),
            runs_removed=change.runs_removed,
            runs_added=change.runs_added,
            stations_lost=stations(change.stations_lost),
            stations_gained=stations(change.stations_gained),
            segments_lost=segments(change.segments_lost),
            segments_gained=segments(change.segments_gained),
            segments_kept=segments(change.segments_kept),
        )

    lines = [line(change) for change in changes]
    return Comparison(
        city=city,
        old=Side(date=old, timetable=a.version, trips=sum(x.old.trips for x in lines)),
        new=Side(date=new, timetable=b.version, trips=sum(x.new.trips for x in lines)),
        stations=[Stop(name=known[s].name, lon=known[s].lon, lat=known[s].lat) for s in ordered],
        lines=lines,
    )


@app.get("/api/network")
def network(
    city: Annotated[str, Query(description="A city id, as /api/cities lists them")],
    date: dt.date,
    timetable: str | None = None,
) -> NetworkDay:
    """The trips on each link of a city's network on one calendar day."""
    available = silver.timetables()
    if not available:
        raise HTTPException(503, "No Silver timetables found; run the transform first")
    chosen = _pick(available, timetable, date)
    hops = silver.day_hops(chosen, date, _inside(chosen, city))
    return NetworkDay(
        city=city,
        date=date,
        timetable=chosen.version,
        links=[Link(**row) for row in hops.iter_rows(named=True)],
    )


class VehicleLine(BaseModel):
    mode: str
    line: str
    operator: str | None


class VehicleTrip(BaseModel):
    # Indexes `Day.lines`.
    line: int
    headsign: str
    # Indexes `Day.stations`; the three lists run in parallel.
    stops: list[int]
    # Seconds from midnight of `Day.date`; negative for a trip that began the day before.
    arrivals: list[int]
    departures: list[int]


class Day(BaseModel):
    city: str
    date: dt.date
    timetable: str
    stations: list[Stop]
    lines: list[VehicleLine]
    trips: list[VehicleTrip]


@app.get("/api/vehicles")
def vehicles(
    city: Annotated[str, Query(description="A city id, as /api/cities lists them")],
    date: dt.date,
    timetable: str | None = None,
) -> Day:
    """Everything that moves in a city on a calendar day, for the client to animate."""
    available = silver.timetables()
    if not available:
        raise HTTPException(503, "No Silver timetables found; run the transform first")
    chosen = _pick(available, timetable, date)
    inside = _inside(chosen, city)
    trips = calendar_day(
        silver.day_trips(chosen, date, inside),
        silver.day_trips(chosen, date - dt.timedelta(days=1), inside),
    )
    ids = {station for trip in trips for station in trip.stations}
    known = silver.stations(chosen, ids)
    # A station without coordinates cannot be drawn.
    ordered = sorted(s for s, v in known.items() if v.lon is not None and v.lat is not None)
    index = {station: i for i, station in enumerate(ordered)}
    keys = sorted({trip.line for trip in trips})
    line_index = {key: i for i, key in enumerate(keys)}
    operators = silver.operators(chosen)

    drawn = []
    for trip in trips:
        calls = [
            (index[s], a, d)
            for s, a, d in zip(trip.stations, trip.arrivals, trip.departures, strict=True)
            if s in index
        ]
        if len(calls) < 2:
            continue
        stops, arrivals, departures = (list(column) for column in zip(*calls, strict=True))
        drawn.append(
            VehicleTrip(
                line=line_index[trip.line],
                headsign=trip.headsign,
                stops=stops,
                arrivals=arrivals,
                departures=departures,
            )
        )
    return Day(
        city=city,
        date=date,
        timetable=chosen.version,
        stations=[Stop(name=known[s].name, lon=known[s].lon, lat=known[s].lat) for s in ordered],
        lines=[
            VehicleLine(mode=mode, line=line, operator=operators.get(agency))
            for mode, line, agency in keys
        ],
        trips=drawn,
    )


# What `export_access` writes, and nothing else is served.
ACCESS_FILES = frozenset(
    {
        "index.json",
        "stations.json",
        "hexagons_r6.json",
        "hexagons_r7.json",
        "inequality.json",
        "network.json",
        "figures.json",
        "temporal.json",
        "temporal_stations.json",
        "municipalities.json",
        "frequency.json",
        "modes.json",
        "modes_stations.json",
        "closures.json",
        "closures_stations.json",
    }
)
# One file of values for each hexagon resolution and day and time of the grid, removed mode, or
# closure.
ACCESS_CELLS = re.compile(
    r"cells_r[67]_((weekday|saturday|sunday)_[0-2][0-9][0-5][0-9]"
    r"|no_(bus|rail|tram|ferry|cable)"
    r"|closed_[a-z0-9]+(-[a-z0-9]+)*)\.json"
)


@app.get("/api/access/origin")
def access_origin(
    station: Annotated[int, Query(ge=0, description="`idx` of a station in access/stations.json")],
    day: Annotated[str | None, Query(description="weekday, saturday or sunday")] = None,
    time: Annotated[str | None, Query(description="HH:MM, a time of the grid")] = None,
    without: Annotated[
        str | None, Query(description="a removed mode: bus, rail, tram, ferry or cable")
    ] = None,
    closed: Annotated[
        str | None, Query(description="a closed corridor or cut service, by its name in the index")
    ] = None,
) -> dict:
    """The places reachable from one station within 90 minutes, with minutes taken, at the
    dataset's first departure (one search; the answer is the earliest arrival at each place)."""
    about = access.index()
    if about is None:
        raise HTTPException(404, "No access data; run export_access")
    try:
        return access.reached_from(about, station, day, time, without, closed)
    except access.BadChoice as error:
        raise HTTPException(422, str(error)) from error
    except KeyError:
        raise HTTPException(404, f"No station {station}") from None
    except access.EngineError as error:
        raise HTTPException(503, str(error)) from error


@app.get("/api/access/{name}")
def access_file(name: str) -> FileResponse:
    """One of the files `export_access` wrote."""
    path = access.files_root() / name
    if (name not in ACCESS_FILES and not ACCESS_CELLS.fullmatch(name)) or not path.is_file():
        raise HTTPException(404, f"No file {name}; run export_access")
    return FileResponse(path)
