"""The reachability dataset of one date and time (Sprint 08, Objective 3).

Runs the routing engine over every station for a departure window, and writes what it found:

* `stations.parquet`: per origin station, R(30), R(60), R(90) as the median over the window's
  departures with the 10th and 90th percentile, the typical reach (places reached at no fewer than
  half of the departures), its canton, and the destination accessibility of its place.
* `places.parquet`: per destination place, A(30), A(60), A(90): the origin stations that reach it
  within τ at no fewer than half of the departures.
* `hexagons_r<N>.parquet`: the same on H3 cells, with outlines, for the map.
* `inequality.json`: the Gini coefficient of R(60) (and 30, 90) over the land, with Lorenz curves,
  nationally and per canton, at three H3 resolutions.
* `network.json`: the share of (origin station, destination place) pairs within reach.
* `diagnostics.json`: the engine's run, the checks, and the most and least connected stations.

Destinations are the places in Switzerland; origins are all stations, and the statistics use the
ones in Switzerland. R counts places other than the origin's own.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

import polars as pl

from .access_bundle import build_bundle
from .access_geo import locate
from .silver_paths import access_root, graph_root, silver_root

logger = logging.getLogger(__name__)

TAUS = (30, 60, 90)
RESOLUTIONS = (6, 7, 8)
MAP_RESOLUTION = 7
SAMPLES = 13
BASELINE_DEPART = 12 * 3600
BBOX = "45.7,47.9,5.9,10.6"
#: What can be taken out of the network, by the engine's mode names (Objective 7).
REMOVALS: dict[str, tuple[str, ...]] = {
    "bus": ("bus",),
    "rail": ("rail",),
    "tram": ("tram",),
    "ferry": ("ferry",),
    "cable": ("cable", "funicular"),
}
ALL_MODES = 2**32 - 1


class AccessCheckError(ValueError):
    """The dataset breaks a rule it must keep, so it is not written."""


def engine_binary() -> Path:
    path = Path(
        os.environ.get(
            "ACCESS_BIN",
            Path(__file__).resolve().parents[5] / "domains/ingestion/extract/target/release/access",
        )
    )
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: cargo build --release -p access")
    return path


def gini(values: list[float], weights: list[float]) -> tuple[float, list[tuple[float, float]]]:
    """The weighted Gini coefficient and the points of the Lorenz curve (share of the weight,
    share of the total), lowest value first. 0 is equal; the total of nothing is 0."""
    pairs = sorted(zip(values, weights, strict=True))
    total_w = sum(w for _, w in pairs)
    total_x = sum(x * w for x, w in pairs)
    if total_w <= 0 or total_x <= 0:
        return 0.0, [(0.0, 0.0), (1.0, 1.0)]
    cum_w = cum_x = 0.0
    area = 0.0
    curve = [(0.0, 0.0)]
    for x, w in pairs:
        prev_x = cum_x
        cum_w += w
        cum_x += x * w
        area += (w / total_w) * (prev_x + cum_x) / (2 * total_x)
        curve.append((cum_w / total_w, cum_x / total_x))
    return 1 - 2 * area, curve


def thin(curve: list[tuple[float, float]], points: int = 101) -> list[tuple[float, float]]:
    """The curve at `points` evenly spaced shares of the weight."""
    out: list[tuple[float, float]] = []
    j = 0
    for k in range(points):
        target = k / (points - 1)
        while j < len(curve) - 1 and curve[j + 1][0] < target:
            j += 1
        (w0, x0), (w1, x1) = curve[j], curve[min(j + 1, len(curve) - 1)]
        t = 0.0 if w1 == w0 else (target - w0) / (w1 - w0)
        out.append((round(target, 4), round(x0 + t * (x1 - x0), 6)))
    return out


def _aggregate(samples: pl.DataFrame) -> pl.DataFrame:
    """Per origin: the median, 10th and 90th percentile of the counts over the departures."""
    exprs: list[pl.Expr] = []
    for tau in TAUS:
        col = f"r{tau}"
        exprs += [
            pl.col(col).median().alias(col),
            pl.col(col).quantile(0.1, "nearest").alias(f"{col}_p10"),
            pl.col(col).quantile(0.9, "nearest").alias(f"{col}_p90"),
        ]
    return samples.group_by("origin_idx").agg(
        *exprs, pl.col("stations_reached").median().alias("stations_reached")
    )


def mode_mask(timetable: Path, without: str | None) -> int:
    """The engine's bit mask of the modes that may be ridden when `without` is removed."""
    names = json.loads((timetable / "meta.json").read_text())["modes"]
    removed = REMOVALS[without] if without else ()
    return ALL_MODES & ~sum(1 << i for i, name in enumerate(names) if name in removed)


def dataset_label(depart: int, without: str | None = None, closed: str | None = None) -> str:
    """The folder of a dataset: "1200", "1200_no_bus" with a mode removed, or "1200_closed_<name>"
    with a disruption (`access_closures`)."""
    label = f"{depart // 3600:02d}{depart % 3600 // 60:02d}"
    if closed:
        return f"{label}_closed_{closed}"
    return f"{label}_no_{without}" if without else label


def run_engine(
    timetable: Path,
    out: Path,
    depart: int,
    window: int,
    step: int,
    modes: int = ALL_MODES,
    disruption: Path | None = None,
) -> dict:
    subprocess.run(
        [
            str(engine_binary()),
            "run",
            str(timetable),
            "--out",
            str(out),
            "--depart",
            str(depart),
            "--window",
            str(window),
            "--step",
            str(step),
            "--threads",
            "0",
            "--modes",
            str(modes),
            *(["--disruption", str(disruption)] if disruption else []),
        ],
        check=True,
        capture_output=True,
    )
    return json.loads((out / "diagnostics.json").read_text())


def build_dataset(
    version: str,
    date: dt.date,
    depart: int = BASELINE_DEPART,
    *,
    window: int = 1800,
    step: int = 300,
    without: str | None = None,
    closed: tuple[str, Path] | None = None,
    out: Path | None = None,
) -> Path:
    """`closed` is the name and the `disruption.json` of what is taken out of the timetable."""
    root = access_root() / version
    timetable = root / "timetable" / date.isoformat()
    if not (timetable / "meta.json").exists():
        build_bundle(version, date)
    name, disruption = closed or (None, None)
    label = dataset_label(depart, without, name)
    out = out or root / "reachability" / date.isoformat() / label
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    modes = mode_mask(timetable, without)
    engine = run_engine(timetable, tmp / "engine", depart, window, step, modes, disruption)
    samples = pl.read_parquet(tmp / "engine" / "samples.parquet")
    typical = pl.read_parquet(tmp / "engine" / "typical.parquet")
    destinations = pl.read_parquet(tmp / "engine" / "destinations.parquet")

    graph = graph_root() / version
    nodes = pl.read_parquet(graph / "nodes.parquet", columns=["station_id", "station_name"])
    components = pl.read_parquet(
        graph / "node_metrics.parquet", columns=["station_id", "weak_component"]
    )
    places = pl.read_parquet(graph / "places.parquet").sort("place_id").with_row_index("place_idx")
    base = pl.read_parquet(timetable / "stations.parquet")

    canton, in_ch = locate(base["lat"], base["lon"])
    stations = (
        base.with_columns(canton, in_ch)
        .join(nodes, on="station_id")
        .join(components, on="station_id")
        .join(places.select("place_idx", "place_id"), on="place_idx")
        .join(_aggregate(samples), left_on="station_idx", right_on="origin_idx")
        .join(typical, left_on="station_idx", right_on="origin_idx")
        .join(destinations, on="place_idx")
        .sort("station_idx")
    )
    place_canton, place_in_ch = locate(places["place_lat"], places["place_lon"])
    place_table = (
        places.with_columns(place_canton, place_in_ch)
        .join(destinations, on="place_idx")
        .select(
            "place_idx",
            "place_id",
            "place_name",
            "place_lat",
            "place_lon",
            "n_stations",
            "canton",
            "in_switzerland",
            *[f"a{t}" for t in TAUS],
        )
    )

    checks = _checks(stations, place_table, samples, typical, destinations)
    ch = stations.filter(pl.col("in_switzerland"))
    network = _network(ch, place_table)
    hexes, inequality = _hexagons(stations, ch, timetable, tmp, version)

    stations.drop("dest").write_parquet(tmp / "stations.parquet")
    place_table.write_parquet(tmp / "places.parquet")
    for resolution, frame in hexes.items():
        frame.write_parquet(tmp / f"hexagons_r{resolution}.parquet")
    (tmp / "inequality.json").write_text(
        json.dumps(inequality, indent=1, ensure_ascii=False) + "\n"
    )
    (tmp / "network.json").write_text(json.dumps(network, indent=1, ensure_ascii=False) + "\n")
    diagnostics = {
        "snapshot": version,
        "date": date.isoformat(),
        "depart_secs": depart,
        "window_secs": window,
        "step_secs": step,
        "without": without,
        "closed": name,
        "engine": engine,
        "checks": checks,
        "extremes": _extremes(ch),
        "origins_in_switzerland": ch.height,
        "origins": stations.height,
        "destination_places": int(place_table["in_switzerland"].sum()),
    }
    (tmp / "diagnostics.json").write_text(
        json.dumps(diagnostics, indent=1, ensure_ascii=False) + "\n"
    )
    shutil.rmtree(tmp / "engine", ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.rename(out)
    return out


def _checks(
    stations: pl.DataFrame,
    places: pl.DataFrame,
    samples: pl.DataFrame,
    typical: pl.DataFrame,
    destinations: pl.DataFrame,
) -> dict[str, object]:
    """Rules the dataset must keep; a break raises and nothing is written."""
    problems: list[str] = []
    if samples.filter((pl.col("r30") > pl.col("r60")) | (pl.col("r60") > pl.col("r90"))).height:
        problems.append("R is not non-decreasing in τ for some origin and departure")
    for tau in TAUS:
        if typical[f"typical{tau}"].sum() != destinations[f"a{tau}"].sum():
            problems.append(
                f"pairs counted from the origin side and the destination side differ at {tau}"
            )
    dest = places.filter(pl.col("in_switzerland"))
    comp_places = (
        stations.filter(pl.col("dest"))
        .group_by("weak_component")
        .agg(pl.col("place_idx").n_unique().alias("places"))
    )
    capped = stations.join(comp_places, on="weak_component", how="left").with_columns(
        pl.col("places").fill_null(0)
    )
    too_many = capped.filter(pl.col("r90_p90") > pl.col("places"))
    if too_many.height:
        problems.append(f"{too_many.height} origins reach more places than their component holds")
    if dest.filter(pl.col("a90") > stations.height).height:
        problems.append("a destination is reached by more origins than there are stations")
    if problems:
        raise AccessCheckError("; ".join(problems))
    return {
        "r_non_decreasing_in_tau": True,
        "origin_and_destination_pair_counts_equal": True,
        "r90_within_component": True,
        "pairs": {f"within_{tau}": int(typical[f"typical{tau}"].sum()) for tau in TAUS},
    }


def _network(ch: pl.DataFrame, places: pl.DataFrame) -> dict[str, object]:
    """The share of (origin station, destination place) pairs reached within τ at no fewer than
    half of the departures. An origin's own place is not a destination of it."""
    dest = places.filter(pl.col("in_switzerland"))
    n_dest = dest.height
    dest_places = set(dest["place_idx"].to_list())
    ch = ch.with_columns(
        (n_dest - pl.col("place_idx").is_in(list(dest_places)).cast(pl.Int64)).alias("possible")
    )

    def share(frame: pl.DataFrame) -> dict[str, object]:
        possible = int(frame["possible"].sum())
        return {
            "origins": frame.height,
            "possible_pairs": possible,
            **{
                f"share_{tau}": (frame[f"typical{tau}"].sum() / possible) if possible else 0.0
                for tau in TAUS
            },
        }

    return {
        "definition": "pairs (origin station in Switzerland, destination place in Switzerland, "
        "not the origin's own) within τ at no fewer than half of the window's departures",
        "destination_places": n_dest,
        "national": share(ch),
        "cantons": {
            ak: share(ch.filter(pl.col("canton") == ak))
            for ak in sorted(x for x in ch["canton"].unique().to_list() if x)
        },
    }


def _extremes(ch: pl.DataFrame) -> dict[str, list[dict[str, object]]]:
    columns = ["station_name", "canton", "r30", "r60", "r90"]
    best = ch.sort("r60", descending=True).head(10).select(columns)
    worst = ch.sort(["r60", "r90"]).head(10).select(columns)
    return {"most_connected": best.to_dicts(), "least_connected": worst.to_dicts()}


def _hexagons(
    stations: pl.DataFrame, ch: pl.DataFrame, timetable: Path, tmp: Path, version: str
) -> tuple[dict[int, pl.DataFrame], dict[str, object]]:
    cache = access_root() / version / "hexagons"
    cache.mkdir(parents=True, exist_ok=True)
    frames: dict[int, pl.DataFrame] = {}
    inequality: dict[str, object] = {
        "definition": "Gini coefficient of R over the land, each hexagon weighted by the share of "
        "its sample points inside Switzerland (13 per hexagon); a land hexagon with no station "
        "counts as R = 0. It measures geographical, not population, equality.",
        "resolutions": {},
    }
    for resolution in RESOLUTIONS:
        cells = _cells(resolution, timetable, cache)
        station_cells = pl.read_parquet(cache / f"station_cells_r{resolution}.parquet")
        per_cell = (
            ch.join(station_cells, on="station_idx")
            .group_by("cell")
            .agg(
                pl.len().alias("n_stations"),
                *[pl.col(f"r{t}").median().alias(f"r{t}") for t in TAUS],
                *[pl.col(f"a{t}").median().alias(f"a{t}") for t in TAUS],
            )
        )
        frame = (
            cells.join(per_cell, on="cell", how="left")
            .with_columns(pl.col("n_stations").fill_null(0))
            .with_columns(
                *[pl.col(f"r{t}").fill_null(0.0) for t in TAUS],
                *[pl.col(f"a{t}").fill_null(0.0) for t in TAUS],
            )
            .with_columns(
                pl.when(pl.col("n_stations") > 0)
                .then(pl.max_horizontal(pl.col("land"), pl.lit(1 / SAMPLES)))
                .otherwise(pl.col("land"))
                .alias("weight")
            )
            .filter(pl.col("weight") > 0)
            .sort("cell")
        )
        frames[resolution] = frame.drop([c for c in frame.columns if c.startswith("share_")])
        result: dict[str, object] = {
            "cells": frame.height,
            "land_cells": int((frame["land"] > 0).sum()),
        }
        for tau in TAUS:
            g, curve = gini(frame[f"r{tau}"].to_list(), frame["weight"].to_list())
            entry: dict[str, object] = {"gini": round(g, 4)}
            if resolution == MAP_RESOLUTION:
                entry["lorenz"] = thin(curve)
                entry["cantons"] = {}
                for ak in sorted(c for c in cells["canton"].unique().to_list() if c):
                    weights = (
                        frame[f"share_{ak}"].to_list() if f"share_{ak}" in frame.columns else []
                    )
                    if weights and sum(weights) > 0:
                        gc, cc = gini(frame[f"r{tau}"].to_list(), weights)
                        entry["cantons"][ak] = {"gini": round(gc, 4), "lorenz": thin(cc)}
            result[f"r{tau}"] = entry
        inequality["resolutions"][str(resolution)] = result  # type: ignore[index]
    return frames, inequality


def _cells(resolution: int, timetable: Path, cache: Path) -> pl.DataFrame:
    """The cells that cover the country: outline, land share, and the share in each canton."""
    path = cache / f"cells_land_r{resolution}.parquet"
    if path.exists():
        return pl.read_parquet(path)
    subprocess.run(
        [
            str(engine_binary()),
            "hexes",
            str(timetable / "stations.parquet"),
            "--out",
            str(cache),
            "--resolution",
            str(resolution),
            "--bbox",
            BBOX,
        ],
        check=True,
        capture_output=True,
    )
    cells = pl.read_parquet(cache / f"cells_r{resolution}.parquet")
    samples = pl.read_parquet(cache / f"cell_samples_r{resolution}.parquet")
    canton, in_ch = locate(samples["lat"], samples["lon"])
    samples = samples.with_columns(canton, in_ch)
    land = samples.group_by("cell").agg(
        (pl.col("in_switzerland").sum() / SAMPLES).alias("land"),
    )
    shares = (
        samples.filter(pl.col("canton").is_not_null())
        .group_by("cell", "canton")
        .agg((pl.len() / SAMPLES).alias("share"))
        .pivot(on="canton", index="cell", values="share")
        .rename(lambda c: c if c == "cell" else f"share_{c}")
    )
    main = (
        samples.filter(pl.col("canton").is_not_null())
        .group_by("cell", "canton")
        .len()
        .sort(["cell", "len", "canton"], descending=[False, True, False])
        .group_by("cell", maintain_order=True)
        .first()
        .select("cell", "canton")
    )
    out = (
        cells.join(land, on="cell")
        .join(shares, on="cell", how="left")
        .join(main, on="cell", how="left")
        .with_columns(pl.col(c).fill_null(0.0) for c in shares.columns if c != "cell")
    )
    out.write_parquet(path)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Reachability dataset for a date and time")
    parser.add_argument("date", help="YYYY-MM-DD")
    parser.add_argument("--time", default="12:00", help="HH:MM, the first departure")
    parser.add_argument("--without", choices=list(REMOVALS), help="a mode to take out")
    parser.add_argument("--version", default=None, help="snapshot; default: latest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    hh, mm = (int(x) for x in args.time.split(":"))
    version = args.version or (silver_root() / "latest").resolve().name
    date = dt.date.fromisoformat(args.date)
    print(build_dataset(version, date, hh * 3600 + mm * 60, without=args.without))


if __name__ == "__main__":
    main()
