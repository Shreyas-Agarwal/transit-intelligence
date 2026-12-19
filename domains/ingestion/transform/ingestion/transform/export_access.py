"""Exports a reachability dataset (`access_dataset`) as the files the Access page reads.

    python -m ingestion.transform.export_access 2027-01-19 --out ../../web/static/data

writes `<out>/access/`:

* `index.json`: what the files describe (snapshot, date, departures) and where the engine's
  timetable is, so the API can answer for one origin;
* `hexagons_r6.json`, `hexagons_r7.json`: H3 cells with outlines, R and A, as columns;
* `stations.json`: the stations in Switzerland with R and A, as columns;
* `inequality.json`, `network.json`: copied as they are.

Resolution 8 (59,000 cells) is for the Gini only and is not exported.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from pathlib import Path

import polars as pl

from .silver_paths import access_root

FORMAT = 1
MAP_RESOLUTIONS = (6, 7)
TAUS = (30, 60, 90)
HEX_NOTE = (
    "R is the median over the departures of the places reached within τ, the origin's own place "
    "left out; A the places that reach it. A hexagon takes the median over the Swiss stations "
    "inside it, and is 0 if it has none."
)


def _round(values: list[float], digits: int) -> list[float]:
    return [round(v, digits) for v in values]


def _hexagons(frame: pl.DataFrame) -> dict[str, object]:
    frame = frame.sort("cell")
    outline = [_round(o, 4) for o in frame["outline"].to_list()]
    out: dict[str, object] = {
        "cells": frame.height,
        "id": frame["cell"].to_list(),
        "outline": outline,
        "land": _round(frame["land"].to_list(), 3),
        "canton": frame["canton"].to_list(),
        "stations": frame["n_stations"].to_list(),
    }
    for tau in TAUS:
        out[f"r{tau}"] = _round(frame[f"r{tau}"].to_list(), 1)
    for tau in TAUS:
        out[f"a{tau}"] = _round(frame[f"a{tau}"].to_list(), 1)
    return out


def _stations(frame: pl.DataFrame) -> dict[str, object]:
    frame = frame.filter(pl.col("in_switzerland")).sort("station_idx")
    out: dict[str, object] = {
        "count": frame.height,
        "idx": frame["station_idx"].to_list(),
        "name": frame["station_name"].to_list(),
        "lat": _round(frame["lat"].to_list(), 5),
        "lon": _round(frame["lon"].to_list(), 5),
        "canton": frame["canton"].to_list(),
    }
    for tau in TAUS:
        out[f"r{tau}"] = _round(frame[f"r{tau}"].to_list(), 1)
    for tau in TAUS:
        out[f"a{tau}"] = frame[f"a{tau}"].to_list()
    return out


def export_access(version: str, date: dt.date, label: str, out: Path) -> Path:
    """Writes `<out>/access/`, replacing what was there."""
    root = access_root() / version
    dataset = root / "reachability" / date.isoformat() / label
    diagnostics = json.loads((dataset / "diagnostics.json").read_text())
    target = out / "access"
    tmp = out / "access.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    stations = pl.read_parquet(dataset / "stations.parquet")
    write = lambda name, body: (tmp / name).write_text(  # noqa: E731
        json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
    )
    write("stations.json", _stations(stations))
    for resolution in MAP_RESOLUTIONS:
        write(
            f"hexagons_r{resolution}.json",
            _hexagons(pl.read_parquet(dataset / f"hexagons_r{resolution}.parquet")),
        )
    shutil.copy(dataset / "inequality.json", tmp / "inequality.json")
    shutil.copy(dataset / "network.json", tmp / "network.json")
    depart = int(diagnostics["depart_secs"])
    write(
        "index.json",
        {
            "format": FORMAT,
            "snapshot": version,
            "date": date.isoformat(),
            "time": f"{depart // 3600:02d}:{depart % 3600 // 60:02d}",
            "depart_secs": depart,
            "window_secs": diagnostics["window_secs"],
            "step_secs": diagnostics["step_secs"],
            "taus": list(TAUS),
            "resolutions": list(MAP_RESOLUTIONS),
            "map_resolution": 7,
            "origins_in_switzerland": diagnostics["origins_in_switzerland"],
            "destination_places": diagnostics["destination_places"],
            "extremes": diagnostics["extremes"],
            "note": HEX_NOTE,
            "timetable": f"{version}/timetable/{date.isoformat()}",
        },
    )
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    return target


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export a reachability dataset for the web")
    parser.add_argument("date", help="YYYY-MM-DD")
    parser.add_argument("--time", default="12:00", help="HH:MM, the first departure")
    parser.add_argument("--version", default=None, help="snapshot; default: the newest")
    parser.add_argument("--out", type=Path, required=True, help="the web data folder")
    args = parser.parse_args(argv)
    version = args.version or sorted(p.name for p in access_root().iterdir() if p.is_dir())[-1]
    hh, mm = (int(x) for x in args.time.split(":"))
    print(export_access(version, dt.date.fromisoformat(args.date), f"{hh:02d}{mm:02d}", args.out))


if __name__ == "__main__":
    main()
