"""The Access page's one live question: which places can be reached from one station.

The rest of the page reads files (`export_access` writes them). This asks the routing engine,
`access serve`, a Rust process that keeps the timetable of the dataset in memory and answers an
origin in a few milliseconds. It is started on the first question and kept."""

from __future__ import annotations

import json
import os
import select
import subprocess
import threading
import time as time_module
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import polars as pl

from . import silver

ANSWER_TIMEOUT_S = 30.0
START_TIMEOUT_S = 120.0


class EngineError(RuntimeError):
    """The engine is missing, did not start or did not answer."""


def engine_binary() -> Path:
    configured = os.environ.get("ACCESS_BIN")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "ingestion/extract/target/release/access"


def files_root() -> Path:
    return silver.export_root() / "access"


def index() -> dict | None:
    """What `export_access` says about its files, or `None` if it has not been run."""
    path = files_root() / "index.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text())


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float


@lru_cache(maxsize=2)
def _places(path: Path) -> dict[int, Place]:
    frame = pl.read_parquet(path, columns=["place_idx", "place_name", "place_lat", "place_lon"])
    return {
        int(i): Place(name, lat, lon)
        for i, name, lat, lon in frame.iter_rows()
        if lat is not None and lon is not None
    }


class Engine:
    """One `access serve` process, asked one origin at a time."""

    def __init__(self, timetable: Path, depart: int, disruption: Path | None = None) -> None:
        self.timetable = timetable
        self.depart = depart
        self.disruption = disruption
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def _start(self) -> subprocess.Popen[str]:
        binary = engine_binary()
        if not binary.is_file():
            raise EngineError(f"The routing engine is not built: {binary}")
        command = [str(binary), "serve", str(self.timetable), "--depart", str(self.depart)]
        if self.disruption is not None:
            command += ["--disruption", str(self.disruption)]
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        ready = self._read(process, START_TIMEOUT_S)
        if not ready.get("ready"):
            process.kill()
            raise EngineError("The routing engine did not start")
        return process

    @staticmethod
    def _read(process: subprocess.Popen[str], timeout: float) -> dict:
        assert process.stdout is not None
        waiting, _, _ = select.select([process.stdout], [], [], timeout)
        line = process.stdout.readline() if waiting else ""
        if not line:
            process.kill()
            raise EngineError("The routing engine did not answer")
        return json.loads(line)

    def ask(self, station: int, depart: int, modes: int | None = None) -> dict:
        """The engine's answer for one origin: `[place, seconds]` pairs within the horizon.
        `modes` is the mask of the modes that may be ridden, all of them when it is not given."""
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._process = self._start()
            process = self._process
            assert process.stdin is not None
            try:
                line = f"{station} {depart}" if modes is None else f"{station} {depart} {modes}"
                process.stdin.write(line + "\n")
                process.stdin.flush()
                return self._read(process, ANSWER_TIMEOUT_S)
            except (BrokenPipeError, OSError) as error:
                process.kill()
                self._process = None
                raise EngineError("The routing engine stopped") from error

    def close(self) -> None:
        with self._lock:
            if self._process is not None:
                self._process.kill()
                self._process = None


_engines: dict[tuple[Path, Path | None], Engine] = {}
_choosing = threading.Lock()


def engine_for(timetable: str, depart: int, disruption: Path | None = None) -> Engine:
    """The engine of a timetable. Only one disrupted timetable is kept in memory at a time; the
    next one asked for takes its place."""
    key = (silver.access_root() / timetable, disruption)
    with _choosing:
        if key not in _engines:
            if disruption is not None:
                for other in [k for k in _engines if k[1] is not None]:
                    _engines.pop(other).close()
            _engines[key] = Engine(key[0], depart, disruption)
        return _engines[key]


class BadChoice(ValueError):
    """A day or time the dataset has no search for."""


def choose(about: dict, day: str | None, time: str | None) -> tuple[str, str, str]:
    """The (day, date, time) asked for, the baseline when neither is given."""
    grid = about.get("grid") or {"days": {"weekday": about["date"]}, "times": [about["time"]]}
    day = day or "weekday"
    time = time or about["time"]
    if day not in grid["days"]:
        raise BadChoice(f"No day called {day}; the choices are {', '.join(grid['days'])}")
    if time not in grid["times"]:
        raise BadChoice(f"No time {time}; the choices are {', '.join(grid['times'])}")
    return day, grid["days"][day], time


def mask_without(about: dict, mode: str | None, date: str, time: str) -> int | None:
    """The engine's mask with `mode` removed, which the dataset has at its baseline only."""
    if mode is None:
        return None
    masks = about.get("without") or {}
    if mode not in masks:
        raise BadChoice(f"No removal of {mode}; the choices are {', '.join(masks) or 'none'}")
    if (date, time) != (about["date"], about["time"]):
        raise BadChoice(f"A mode is removed on {about['date']} at {about['time']} only")
    return masks[mode]


def disruption_of(about: dict, closed: str | None, date: str, time: str) -> Path | None:
    """What the engine takes out when `closed` is, which the dataset has at its baseline only."""
    if closed is None:
        return None
    known = [c["slug"] for c in about.get("closed") or []]
    if closed not in known:
        raise BadChoice(f"No closure called {closed}; the choices are {', '.join(known) or 'none'}")
    if (date, time) != (about["date"], about["time"]):
        raise BadChoice(f"A closure is on {about['date']} at {about['time']} only")
    return silver.access_root() / about["snapshot"] / "closures" / closed / "disruption.json"


def reached_from(
    about: dict,
    station: int,
    day: str | None = None,
    time: str | None = None,
    without: str | None = None,
    closed: str | None = None,
) -> dict:
    """The places reached from `station` within 90 minutes of a departure on one day and time of
    the grid (the baseline when none is given), or at the baseline without one mode or with one
    corridor closed."""
    started = time_module.perf_counter()
    day, date, time = choose(about, day, time)
    if without and closed:
        raise BadChoice("A mode or a corridor can be taken out, not both")
    modes = mask_without(about, without, date, time)
    disruption = disruption_of(about, closed, date, time)
    hours, minutes = (int(x) for x in time.split(":"))
    depart = hours * 3600 + minutes * 60
    timetable = f"{about['snapshot']}/timetable/{date}"
    answer = engine_for(timetable, depart, disruption).ask(station, depart, modes)
    if "error" in answer:
        raise KeyError(station)
    dataset = (
        silver.access_root()
        / about["snapshot"]
        / "reachability"
        / about["date"]
        / about["time"].replace(":", "")
    )
    places = _places(dataset / "places.parquet")
    reached = [
        {"name": p.name, "lat": p.lat, "lon": p.lon, "minutes": round(seconds / 60, 1)}
        for place, seconds in answer["places"]
        if (p := places.get(place)) is not None
    ]
    return {
        "station": station,
        "day": day,
        "depart": time,
        "date": date,
        "without": without,
        "closed": closed,
        "places": sorted(reached, key=lambda r: r["minutes"]),
        "took_ms": round((time_module.perf_counter() - started) * 1000),
    }
