"""Exports a reachability dataset (`access_dataset`) as the files the Access page reads.

    python -m ingestion.transform.export_access 2027-01-19 --out ../../web/static/data

writes `<out>/access/`:

* `index.json`: what the files describe (snapshot, date, departures) and where the engine's
  timetable is, so the API can answer for one origin;
* `hexagons_r6.json`, `hexagons_r7.json`: H3 cells with outlines, R and A, as columns;
* `stations.json`: the stations in Switzerland with R and A, as columns;
* `inequality.json`, `network.json`: copied as they are.

With a temporal dataset (`access_temporal`) next to it, also:

* `cells_r<N>_<day>_<HHMM>.json`: the values of every hexagon for each day and time of the grid,
  in the order of `hexagons_r<N>.json`;
* `temporal.json`: per canton and time, the median R(60) and the share under the floor, and the
  first findings;
* `temporal_stations.json`: R(60) of each station at every time, the ratios and the last departures;
* `figures.json`: for each day and time, the network share (nationally and per canton), the Gini at
  each hexagon resolution and the Lorenz curves.

With a frequency dataset (`access_frequency`) next to it, also:

* `municipalities.json`: the municipality polygons with their service, modes, reach and index as
  properties; `decile` marks the lowest tenth of R(60);
* `frequency.json`: the summary (lowest frequency, bus-only, rail on some days only, the lowest
  decile), the ten hubs and the cantons' table.

With a mode dataset (`access_modes`) next to it, also:

* `cells_r<N>_no_<mode>.json`: the values of every hexagon at the baseline without a mode;
* `modes.json`: for each removed mode the figures and the cantons, and the findings;
* `modes_stations.json`: R(60) of each station with every mode and without each one.

With closures (`access_closures`) next to it, also:

* `cells_r<N>_closed_<name>.json`: the values of every hexagon at the baseline with a corridor
  closed or a service cut;
* `closures.json`: for each of them the figures and the cantons, and the findings of all scenarios;
* `closures_stations.json`: R(60) of each station undisturbed and in each of them.

Resolution 8 (59,000 cells) is for the Gini only and is not exported.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from collections.abc import Callable
from pathlib import Path

import polars as pl

from .access_dataset import REMOVALS, dataset_label, mode_mask
from .access_geo import BOUNDARIES
from .access_temporal import FLOOR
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


def _values(frame: pl.DataFrame) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for tau in TAUS:
        out[f"r{tau}"] = _round(frame[f"r{tau}"].to_list(), 1)
    for tau in TAUS:
        out[f"a{tau}"] = _round(frame[f"a{tau}"].to_list(), 1)
    return out


def _figures(folder: Path) -> dict[str, object]:
    """The network share, the Gini and the Lorenz curves of one dataset."""
    network = json.loads((folder / "network.json").read_text())
    inequality = json.loads((folder / "inequality.json").read_text())["resolutions"]
    return {
        "share": {
            scope: [share[f"share_{tau}"] for tau in TAUS]
            for scope, share in {"CH": network["national"], **network["cantons"]}.items()
        },
        "gini": {res: [inequality[res][f"r{tau}"]["gini"] for tau in TAUS] for res in inequality},
        "lorenz": [inequality[str(MAP_RESOLUTIONS[-1])][f"r{tau}"]["lorenz"] for tau in TAUS],
    }


def _cell_values(folder: Path, resolution: int, tmp: Path) -> dict[str, list[float]]:
    """The values of a dataset's hexagons, which must be those of the exported baseline."""
    order = json.loads((tmp / f"hexagons_r{resolution}.json").read_text())["id"]
    frame = pl.read_parquet(folder / f"hexagons_r{resolution}.parquet").sort("cell")
    if frame["cell"].to_list() != order:
        raise ValueError(f"{folder} has other hexagons than the baseline")
    return _values(frame)


def _modes(
    root: Path, date: dt.date, depart: int, tmp: Path, write: Callable[[str, object], None]
) -> dict[str, int]:
    """The files of the network without each mode; returns the engine's mask for each."""
    folder = root / "modes"
    cantons = pl.read_parquet(folder / "cantons.parquet")
    without: dict[str, object] = {}
    for mode in REMOVALS:
        dataset = root / "reachability" / date.isoformat() / dataset_label(depart, mode)
        for resolution in MAP_RESOLUTIONS:
            write(f"cells_r{resolution}_no_{mode}.json", _cell_values(dataset, resolution, tmp))
        without[mode] = {
            "figures": _figures(dataset),
            "cantons": cantons.select(
                "canton",
                "stations",
                pl.col(f"median_r60_no_{mode}").alias("median_r60"),
                pl.col(f"under_floor_no_{mode}").alias("share_under_floor"),
            ).to_dicts(),
        }
    summary = json.loads((folder / "summary.json").read_text())
    write("modes.json", {"without": without, "summary": summary})
    stations = pl.read_parquet(folder / "stations.parquet").sort("station_idx")
    write(
        "modes_stations.json",
        {
            "idx": stations["station_idx"].to_list(),
            "all": stations["r60"].to_list(),
            **{mode: stations[f"r60_no_{mode}"].to_list() for mode in REMOVALS},
        },
    )
    timetable = root / "timetable" / date.isoformat()
    return {mode: mode_mask(timetable, mode) for mode in REMOVALS}


def _closures(
    root: Path, date: dt.date, depart: int, tmp: Path, write: Callable[[str, object], None]
) -> list[dict[str, str]]:
    """The files of the closed corridors and cut services; returns which there are."""
    folder = root / "closures"
    summary = json.loads((folder / "summary.json").read_text())
    stations = pl.read_parquet(folder / "stations.parquet").sort("station_idx")
    # Lost interchanges have findings but no map of their own.
    mapped = [s for s in summary["scenarios"] if s["slug"] in stations.columns]
    closed: dict[str, object] = {}
    for slug in (s["slug"] for s in mapped):
        dataset = root / "reachability" / date.isoformat() / dataset_label(depart, closed=slug)
        for resolution in MAP_RESOLUTIONS:
            write(f"cells_r{resolution}_closed_{slug}.json", _cell_values(dataset, resolution, tmp))
        reach = pl.read_parquet(dataset / "stations.parquet").filter(pl.col("in_switzerland"))
        closed[slug] = {
            "figures": _figures(dataset),
            "cantons": reach.filter(pl.col("canton").is_not_null())
            .group_by("canton")
            .agg(
                pl.len().alias("stations"),
                pl.col("r60").median().alias("median_r60"),
                (pl.col("r60") < FLOOR).mean().alias("share_under_floor"),
            )
            .sort("canton")
            .to_dicts(),
        }
    write("closures.json", {"closed": closed, "summary": summary})
    write(
        "closures_stations.json",
        {
            ("idx" if c == "station_idx" else c): stations[c].to_list()
            for c in ("station_idx", "all", *closed)
        },
    )
    return [{k: s[k] for k in ("slug", "kind", "name")} for s in mapped]


def _temporal(root: Path, tmp: Path, write: Callable[[str, object], None]) -> dict[str, object]:
    """The files of the time and day grid; returns what the index says about it."""
    temporal = root / "temporal"
    summary = json.loads((temporal / "summary.json").read_text())
    grid = pl.read_parquet(temporal / "grid.parquet")
    days = {
        day: dt.date.fromisoformat(date)
        for day, date in json.loads((temporal / "days.json").read_text()).items()
    }
    times = sorted(grid["time"].unique().to_list())
    for resolution in MAP_RESOLUTIONS:
        for day, date in days.items():
            for time in times:
                cells = root / "reachability" / date.isoformat() / time.replace(":", "")
                write(
                    f"cells_r{resolution}_{day}_{time.replace(':', '')}.json",
                    _cell_values(cells, resolution, tmp),
                )
    figures: dict[str, object] = {}
    for day, date in days.items():
        for time in times:
            folder = root / "reachability" / date.isoformat() / time.replace(":", "")
            figures[f"{day}_{time.replace(':', '')}"] = _figures(folder)
    write("figures.json", figures)
    stations = pl.read_parquet(temporal / "stations.parquet").sort("station_idx")
    # The quiet flags follow from R(60) and the floor, so they are not sent.
    skipped = ("station_name", "lat", "lon", "canton")
    columns = [
        c for c in stations.columns if c not in skipped and not c.startswith("quiet_after_22")
    ]
    write(
        "temporal_stations.json",
        {
            "idx": stations["station_idx"].to_list(),
            **{
                c: [
                    None if v is None else round(v, 3) if isinstance(v, float) else v
                    for v in stations[c].to_list()
                ]
                for c in columns
                if c != "station_idx"
            },
        },
    )
    write(
        "temporal.json",
        {
            "cantons": pl.read_parquet(temporal / "cantons.parquet").to_dicts(),
            "summary": summary,
        },
    )
    return {
        "days": {day: date.isoformat() for day, date in days.items()},
        "times": times,
        "floor": summary["national"]["floor"],  # type: ignore[index]
    }


def _municipalities(frequency: Path, write: Callable[[str, object], None]) -> None:
    """The polygons of every municipality with a station, carrying its figures as properties."""
    rows = pl.read_parquet(frequency / "municipalities.parquet")
    threshold = float(
        json.loads((frequency / "summary.json").read_text())["bottom_decile"]["r60_threshold"]
    )
    rows = rows.with_columns((pl.col("r60") <= threshold).alias("decile"))
    drop = {"best_station", "stations", "r60_median"}
    figures = {
        row["bfs"]: {
            k: (round(v, 3) if isinstance(v, float) else v)
            for k, v in row.items()
            if k not in drop and k not in ("name", "canton")
        }
        for row in rows.iter_rows(named=True)
    }
    source = json.loads((BOUNDARIES / "municipalities-ch.geojson").read_text())

    def ring(points: list[list[float]]) -> list[list[float]]:
        return [[round(x, 4), round(y, 4)] for x, y in points]

    features = []
    for feature in source["features"]:
        bfs = int(feature["properties"]["bfs"])
        if bfs not in figures:
            continue  # no station inside: nothing to say about it
        geometry = feature["geometry"]
        coordinates = (
            [[ring(r) for r in poly] for poly in geometry["coordinates"]]
            if geometry["type"] == "MultiPolygon"
            else [ring(r) for r in geometry["coordinates"]]
        )
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "name": feature["properties"]["name"],
                    "canton": feature["properties"]["canton"],
                    **figures[bfs],
                },
                "geometry": {"type": geometry["type"], "coordinates": coordinates},
            }
        )
    write("municipalities.json", {"type": "FeatureCollection", "features": features})
    summary = json.loads((frequency / "summary.json").read_text())
    summary["cantons"] = pl.read_parquet(frequency / "cantons.parquet").to_dicts()
    write("frequency.json", summary)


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
    if (root / "frequency" / "summary.json").exists():
        _municipalities(root / "frequency", write)
    depart = int(diagnostics["depart_secs"])
    has_modes = (root / "modes" / "summary.json").exists()
    without = _modes(root, date, depart, tmp, write) if has_modes else None
    has_closures = (root / "closures" / "summary.json").exists()
    closed = _closures(root, date, depart, tmp, write) if has_closures else None
    grid = _temporal(root, tmp, write) if (root / "temporal" / "summary.json").exists() else None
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
            "grid": grid,
            # What can be removed, with the mode mask the engine takes for it.
            "without": without,
            # The corridors that can be closed and the services that can be cut.
            "closed": closed,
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
