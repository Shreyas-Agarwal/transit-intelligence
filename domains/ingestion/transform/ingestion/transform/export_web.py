"""Browser-ready export of a graph snapshot for `domains/web` (ADR 0012).

`python -m ingestion.transform.export_web CITY [CITY ...] --out DIR [--version V]
[--map-only CITY] [--facts FILE]`

Writes a folder `DIR/<city id>` for each city, and `DIR/cities.json`, the list the site's city
selector reads, in the order given (the first is the site's default). Each folder holds only what
the site reads: `nodes.parquet`, `edges.parquet` (with each
line's coordinates), `weights.parquet` and `meta.json`, and for the analysis
page `walks.parquet`, `contexts.parquet` and `cuts.parquet` (`resilience.py`). The delay
page's files (`cascade_export.py`) are written too once `cascade_experiments` has
run for the snapshot. `--facts` writes the
same metadata of every city, with the few findings the home page quotes, to a second file,
by city id, which that page is built from.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

import polars as pl

from .cascade_export import FILES as DELAY_FILES
from .cascade_export import export_delays, latest_experiments
from .city import City, CityError, get_city
from .city_view import CityViewError, city_view
from .contract import CONTRACT_VERSION
from .paths import bronze_root, is_snapshot_dir
from .resilience import ALL_DAY, cut_impacts, walk_links
from .silver_paths import cascade_root, silver_root

# The cases the home page quotes: weak points on weekdays with walks up to this
# far, and how often holds of these lengths make no other trip late.
QUOTED_WALK_M = 250
QUOTED_HOLDS_S = (300, 480)


class ExportError(RuntimeError):
    """The snapshot is missing, outdated or unfit to be drawn."""


def _weak_points(contexts: pl.DataFrame) -> dict[str, object]:
    row = contexts.filter(
        (pl.col("day") == "weekdays")
        & (pl.col("band") == ALL_DAY)
        & (pl.col("walk_m") == QUOTED_WALK_M)
    ).row(0, named=True)
    return {
        "walk_m": QUOTED_WALK_M,
        "stations_cut": row["station_cuts"],
        "stations": row["stations"],
    }


def _holds(delay_file: Path) -> dict[str, object]:
    profiles = json.loads(delay_file.read_text())["profiles"]
    return {
        "hour": profiles["duration_hour"],
        "reaching_nobody": [
            {"minutes": row["delay_s"] // 60, "share": round(row["share_reaching_nobody"], 4)}
            for row in profiles["duration"]
            if row["delay_s"] in QUOTED_HOLDS_S
        ],
    }


# The files of the analysis page; the delay page's are in `cascade_export.py`.
ANALYSIS_FILES = ("walks", "contexts", "cuts")


def export_web(
    out: Path, city: City, version: str | None = None, analysis: bool = True
) -> dict[str, object]:
    """Exports the view of `city` on `version` (default: the latest graph) into `out` and
    returns the metadata written. Without `analysis` it writes the map and nothing more: the
    single-point-of-failure search is quadratic in the stations, which a country has too many
    of, and the delays need a sweep of the city."""
    try:
        view = city_view(city, version)
    except CityViewError as error:
        raise ExportError(str(error)) from None
    version = view.version
    if view.suitability["network_construction"]["status"] == "unsuitable":
        raise ExportError(f"{version} is unsuitable for network construction in {city.name}")

    nodes = view.nodes.join(
        view.node_metrics.select("station_key", "betweenness"),
        on="station_key",
        how="left",
        maintain_order="left",
    ).select(
        "station_key",
        "station_name",
        "station_lon",
        "station_lat",
        (pl.col("relation") == "inside").alias("inside"),
        "betweenness",
    )
    edges = view.edges.join(
        view.edge_geometry.select("edge_key", "coordinates"),
        on="edge_key",
        how="left",
        maintain_order="left",
    ).select(
        "edge_key",
        "mode",
        "source_station_key",
        "target_station_key",
        "coordinates",
        "mean_runtime_s",
    )
    weights = view.edge_weights.select("edge_key", "dow", "band", "trips_per_day")
    frames = {"nodes": nodes, "edges": edges, "weights": weights}
    contexts = None
    if analysis:
        walks = walk_links(view.nodes, view.transfer_edges)
        contexts, cuts = cut_impacts(
            edges, weights, walks, set(nodes.filter("inside")["station_key"])
        )
        frames |= {"walks": walks, "contexts": contexts, "cuts": cuts}

    out.mkdir(parents=True, exist_ok=True)
    for name in ANALYSIS_FILES:
        (out / f"{name}.parquet").unlink(missing_ok=True)
    for name, frame in frames.items():
        frame.write_parquet(out / f"{name}.parquet")

    snapshots = sorted(p.name for p in bronze_root().glob("*") if is_snapshot_dir(p))
    meta: dict[str, object] = {
        "city": {"id": city.id, "name": city.name, "country": city.country},
        "snapshot": version,
        "contract_version": CONTRACT_VERSION,
        "stations": nodes.height,
        "edges": edges.height,
        "weight_rows": weights.height,
        "static_snapshots": len(snapshots),
        "first_snapshot": snapshots[0] if snapshots else version,
        "last_snapshot": snapshots[-1] if snapshots else version,
        # The box the map opens on.
        "region": asdict(city.boundary.bounds()),
        "analysis": analysis,
    }
    if contexts is not None:
        meta["weak_points"] = _weak_points(contexts)
    experiments = latest_experiments(cascade_root(city.id), version) if analysis else None
    # Never leave the files of another day or snapshot beside these.
    for name in DELAY_FILES:
        (out / name).unlink(missing_ok=True)
    if experiments is not None:
        meta["delay_date"] = export_delays(out, silver_root() / version, experiments, city.boundary)
        meta["holds"] = _holds(out / "delay.json")
    meta["delays"] = experiments is not None
    _write_json(out / "meta.json", meta)
    return meta


def _write_json(path: Path, data: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.export_web")
    parser.add_argument("cities", nargs="+", metavar="city", help="city ids from cities.toml")
    parser.add_argument("--out", type=Path, required=True, help="directory for the browser files")
    parser.add_argument("--version", help="graph snapshot to export (default: latest)")
    parser.add_argument(
        "--map-only",
        action="append",
        default=[],
        metavar="city",
        help="export this city's map only, with no analysis or delay files (repeatable)",
    )
    parser.add_argument("--facts", type=Path, help="also write the metadata to this file")
    args = parser.parse_args(argv)
    if len(set(args.cities)) != len(args.cities):
        print("a city is listed twice", file=sys.stderr)
        return 1
    metas: dict[str, dict[str, object]] = {}
    listed: list[dict[str, object]] = []
    try:
        for city_id in args.cities:
            city = get_city(city_id)
            metas[city_id] = export_web(
                args.out / city_id, city, args.version, analysis=city_id not in args.map_only
            )
            listed.append(
                {
                    "id": city.id,
                    "name": city.name,
                    "country": city.country,
                    "region": metas[city_id]["region"],
                    "analysis": metas[city_id]["analysis"],
                    "delays": metas[city_id]["delays"],
                }
            )
            print(
                f"exported {metas[city_id]['snapshot']} for {city_id}: "
                f"{metas[city_id]['stations']} stations, {metas[city_id]['edges']} edges"
            )
            if metas[city_id]["analysis"] and "delay_date" not in metas[city_id]:
                print(
                    f"no delay files for {city_id}: run "
                    f"`python -m ingestion.transform.cascade_experiments {city_id}` "
                    "for this snapshot, then export again"
                )
    except (ExportError, CityError) as error:
        print(error, file=sys.stderr)
        return 1
    _write_json(args.out / "cities.json", {"cities": listed})
    if args.facts:
        _write_json(args.facts, metas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
