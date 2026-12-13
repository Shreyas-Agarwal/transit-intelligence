"""Browser-ready export of a graph snapshot for `domains/web` (ADR 0012).

`python -m ingestion.transform.export_web --out DIR [--version V] [--facts FILE]`

Writes only what the site reads: `nodes.parquet`, `edges.parquet` (with each
line's coordinates), `weights.parquet` and `meta.json`, and for the analysis
page `walks.parquet`, `contexts.parquet` and `cuts.parquet` (`resilience.py`). The delay
page's files (`cascade_export.py`) are written too once `cascade_experiments` has
run for the snapshot. `--facts` writes the
same metadata, with the few findings the home page quotes, to a second file,
which that page is built from.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import polars as pl

from .cascade_export import FILES as DELAY_FILES
from .cascade_export import export_delays, latest_experiments
from .contract import CONTRACT_VERSION
from .paths import bronze_root, is_snapshot_dir
from .resilience import ALL_DAY, cut_impacts, walk_links
from .silver_paths import SilverLayout, cascade_root, graph_root, silver_root
from .subset import ZurichConfig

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


def export_web(out: Path, version: str | None = None) -> dict[str, object]:
    """Exports `version` (default: the latest graph) into `out` and returns the
    metadata written."""
    layout = SilverLayout(graph_root())
    version = version or layout.current_latest_version()
    if version is None:
        raise ExportError("no graph snapshot yet; run the transform first")
    source = layout.final_dir(version)
    if not (source / "contract.json").exists():
        raise ExportError(f"no graph snapshot {version}")

    contract = json.loads((source / "contract.json").read_text())
    if contract["contract_version"] != CONTRACT_VERSION:
        raise ExportError(
            f"{version} has contract version {contract['contract_version']}, "
            f"need {CONTRACT_VERSION}; transform it again"
        )
    suitability = json.loads((source / "suitability.json").read_text())
    if suitability["network_construction"]["status"] == "unsuitable":
        raise ExportError(f"{version} is unsuitable for network construction")

    stations = pl.read_parquet(source / "nodes.parquet")
    nodes = stations.join(
        pl.read_parquet(source / "node_metrics.parquet").select("station_key", "betweenness"),
        on="station_key",
        how="left",
        maintain_order="left",
    ).select(
        "station_key",
        "station_name",
        "station_lon",
        "station_lat",
        (pl.col("geographic_scope") == "inside").fill_null(False).alias("inside"),
        "betweenness",
    )
    edges = (
        pl.read_parquet(source / "edges.parquet")
        .join(
            pl.read_parquet(source / "edge_geometry.parquet").select("edge_key", "coordinates"),
            on="edge_key",
            how="left",
            maintain_order="left",
        )
        .select(
            "edge_key",
            "mode",
            "source_station_key",
            "target_station_key",
            "coordinates",
            "mean_runtime_s",
        )
    )
    weights = pl.read_parquet(source / "edge_weights.parquet").select(
        "edge_key", "dow", "band", "trips_per_day"
    )
    walks = walk_links(stations, pl.read_parquet(source / "transfer_edges.parquet"))
    contexts, cuts = cut_impacts(edges, weights, walks, set(nodes.filter("inside")["station_key"]))

    out.mkdir(parents=True, exist_ok=True)
    for name, frame in (
        ("nodes", nodes),
        ("edges", edges),
        ("weights", weights),
        ("walks", walks),
        ("contexts", contexts),
        ("cuts", cuts),
    ):
        frame.write_parquet(out / f"{name}.parquet")

    snapshots = sorted(p.name for p in bronze_root().glob("*") if is_snapshot_dir(p))
    meta: dict[str, object] = {
        "snapshot": version,
        "contract_version": contract["contract_version"],
        "stations": nodes.height,
        "edges": edges.height,
        "weight_rows": weights.height,
        "static_snapshots": len(snapshots),
        "first_snapshot": snapshots[0] if snapshots else version,
        "last_snapshot": snapshots[-1] if snapshots else version,
        "region": asdict(ZurichConfig()),
        "weak_points": _weak_points(contexts),
    }
    experiments = latest_experiments(cascade_root(), version)
    # Never leave the files of another day or snapshot beside these.
    for name in DELAY_FILES:
        (out / name).unlink(missing_ok=True)
    if experiments is not None:
        meta["delay_date"] = export_delays(out, silver_root() / version, experiments)
        meta["holds"] = _holds(out / "delay.json")
    _write_json(out / "meta.json", meta)
    return meta


def _write_json(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.export_web")
    parser.add_argument("--out", type=Path, required=True, help="directory for the browser files")
    parser.add_argument("--version", help="graph snapshot to export (default: latest)")
    parser.add_argument("--facts", type=Path, help="also write the metadata to this file")
    args = parser.parse_args(argv)
    try:
        meta = export_web(args.out, args.version)
    except ExportError as error:
        print(error, file=sys.stderr)
        return 1
    if args.facts:
        _write_json(args.facts, meta)
    print(f"exported {meta['snapshot']}: {meta['stations']} stations, {meta['edges']} edges")
    if "delay_date" not in meta:
        print(
            "no delay files: run `python -m ingestion.transform.cascade_experiments` "
            "for this snapshot, then export again"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
