"""The one transformation pipeline, run identically regardless of which
`snapshot_iterator` (see `snapshots.py`) supplied the snapshot.

`transform_snapshot` has no knowledge of execution modes, loading, SCD Type 2
persistence, PostgreSQL, or any other downstream consumer. Its sole
responsibility is to turn one Bronze snapshot into one transformed (Silver)
snapshot:

1. Load every Parquet table the Bronze snapshot actually contains.
2. Validate and conform them (`validate.py`, `reliability.py`; ADR 0016) and
   persist the diagnostics. A failing snapshot stops here: no Silver output is
   written for it, mirroring the Bronze downloader's own "never publish
   something broken" invariant.
3. Derive the Zurich operational subset (ADR 0011 — `subset.py`) and publish
   it to `data/silver/static/<version>/`, advancing `latest` (`silver_paths.py`).
   Publication happens after step 4, so the output carries `suitability.json`.
4. Derive the canonical transit graph (`graph.py`) from that *same* version's
   tables and publish it to `data/silver/graph/<version>/`, advancing its own
   `latest` — never from an independently-resolved `latest`, since the
   snapshot already fixes which version this is. Graph construction is
   deliberately isolated from step 3: a graph failure never touches the
   already-published static Silver output, and never leaves `data/silver/graph/latest`
   pointing at a partially-written version.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

import polars as pl

from .diagnostics import build_manifest, write_diagnostics, write_suitability
from .graph import TransitGraph, build_transit_graph
from .identity import StationAliases, build_identity_map, load_station_aliases
from .ids import KeyCollisionError
from .reliability import REJECT_LIMITS, Check, Severity, mark_relationships
from .silver_paths import SilverLayout, graph_root
from .snapshots import Snapshot
from .subset import ZurichConfig, build_zurich_subset
from .suitability import (
    BROKEN_TRIP_SHARE,
    HUB_COUNT,
    STATION_DEFECT_SHARE,
    UNRESOLVED_EVENT_SHARE,
    UNTIMED_EVENT_SHARE,
    assess,
    region_facts,
)
from .validate import ROW_COUNT_RANGE, ValidationReport, validate_snapshot

logger = logging.getLogger(__name__)


@dataclass
class TransformResult:
    snapshot: Snapshot
    validation: ValidationReport
    # None when validation failed — no Silver output was written for this snapshot.
    silver_path: Path | None
    artifact_row_counts: dict[str, int] | None
    # None when validation failed, or when graph construction/publishing itself
    # failed — the static Silver output above is unaffected either way.
    graph_path: Path | None = None
    graph_row_counts: dict[str, int] | None = None
    diagnostics_path: Path | None = None
    # use -> {status, reasons, provisional}; None for a rejected snapshot.
    suitability: dict[str, dict[str, object]] | None = None


def _load_tables(snapshot: Snapshot) -> dict[str, pl.LazyFrame]:
    """Loads every Parquet file present in the snapshot, keyed by GTFS file
    stem (`"stops"`, `"stop_times"`, `"agency"`, ...) — mirrors the Rust
    downloader's own "convert every *.txt present" symmetry, so this doesn't
    need updating whenever the GTFS spec (or this feed) grows an optional file.

    Tables are scanned lazily, never read up front: the nationwide `stop_times`
    alone is ~50M rows, and loading every table eagerly needs well over 7 GB
    before any work starts. Each stage reads only the columns/rows it needs.
    """
    return {path.stem: pl.scan_parquet(path) for path in sorted(snapshot.path.glob("*.parquet"))}


def _write_meta(
    directory: Path, manifest: dict[str, object], report: ValidationReport, **extra: object
) -> None:
    """`contract.json`: the versions that produced these files and every defect
    that was tolerated to produce them — so a consumer (or the realtime join)
    can check compatibility and a human can see what was quarantined."""
    payload = {
        **manifest,
        "snapshot_version": manifest["snapshot_id"],
        "boundary": asdict(ZurichConfig()),
        "warnings": [str(w) for w in report.warnings],
        **extra,
    }
    (directory / "contract.json").write_text(json.dumps(payload, indent=2, sort_keys=True))


def _stage_silver_snapshot(
    snapshot: Snapshot,
    artifacts: dict[str, pl.DataFrame],
    report: ValidationReport,
    manifest: dict[str, object],
    quarantine: dict[str, pl.DataFrame],
) -> Path:
    """Writes the static output to staging; `_publish` makes it visible."""
    staging_dir = SilverLayout().staging_dir(snapshot.version)
    staging_dir.mkdir(parents=True, exist_ok=True)

    for name, df in artifacts.items():
        df.write_parquet(staging_dir / f"{name}.parquet")

    if quarantine:
        (staging_dir / "quarantine").mkdir(exist_ok=True)
        for name, df in quarantine.items():
            df.write_parquet(staging_dir / "quarantine" / f"{name}.parquet")

    _write_meta(
        staging_dir,
        manifest,
        report,
        row_counts={name: df.height for name, df in artifacts.items()},
        quarantined_rows={name: df.height for name, df in quarantine.items()},
    )
    return staging_dir


def _publish(layout: SilverLayout, staging_dir: Path, version: str) -> Path:
    final_dir = layout.publish(staging_dir, version)
    layout.advance_latest_if_newer(version)
    return final_dir


def _write_graph_snapshot(
    snapshot: Snapshot,
    graph: TransitGraph,
    report: ValidationReport,
    manifest: dict[str, object],
    suitability: dict[str, dict[str, object]],
) -> Path:
    layout = SilverLayout(graph_root())
    staging_dir = layout.staging_dir(snapshot.version)
    staging_dir.mkdir(parents=True, exist_ok=True)

    artifacts = graph.artifacts()
    for name, df in artifacts.items():
        df.write_parquet(staging_dir / f"{name}.parquet")
    _write_meta(
        staging_dir,
        manifest,
        report,
        row_counts={name: df.height for name, df in artifacts.items()},
        diagnostics=graph.diagnostics,
    )

    write_suitability(staging_dir, suitability)

    # Only reached once every file above is written — `publish` never sees a
    # half-written staging dir, so `latest` never advances to one either.
    return _publish(layout, staging_dir, snapshot.version)


def _config(aliases: StationAliases) -> dict[str, object]:
    """Everything besides the input and the code that can change the output."""
    return {
        "boundary": asdict(ZurichConfig()),
        "reject_limits": {f"{t}.{f}": limit for (t, f), limit in REJECT_LIMITS.items()},
        "row_count_range": ROW_COUNT_RANGE,
        "suitability": {
            "hubs": HUB_COUNT,
            "station_defect_share": STATION_DEFECT_SHARE,
            "broken_trip_share": BROKEN_TRIP_SHARE,
            "untimed_event_share": UNTIMED_EVENT_SHARE,
            "unresolved_event_share": UNRESOLVED_EVENT_SHARE,
        },
        "station_aliases": sorted([*key, canonical] for key, canonical in aliases.items()),
    }


def transform_snapshot(snapshot: Snapshot) -> TransformResult:
    """Transforms one Bronze snapshot into one transformed snapshot."""
    report = validate_snapshot(snapshot.version, _load_tables(snapshot))
    aliases = load_station_aliases(snapshot.version)
    manifest = build_manifest(snapshot, report, _config(aliases))

    subset = None
    if report.passed and report.conformed is not None:
        try:
            subset = build_zurich_subset(report.conformed.tables, aliases=aliases)
        except KeyCollisionError as error:
            report.checks.append(
                Check(
                    "stops",
                    "key",
                    "collision",
                    "rejected",
                    1,
                    1,
                    severity=Severity.FATAL,
                    note=str(error),
                )  # fmt: skip
            )
            manifest["outcome"] = "rejected"
    if subset is None or report.conformed is None:
        diagnostics_path = write_diagnostics(snapshot, report, manifest)
        return TransformResult(
            snapshot=snapshot,
            validation=report,
            silver_path=None,
            artifact_row_counts=None,
            diagnostics_path=diagnostics_path,
        )

    # The subset and graph stages are handed the conformed, *untyped* tables and
    # type what they need after filtering (see `subset.py`, `graph.py`).
    tables = report.conformed.tables
    artifacts = mark_relationships(subset.artifacts(), report.conformed)
    artifacts["identity_map"] = build_identity_map(subset.stops, subset.routes).with_columns(
        pl.lit(snapshot.version).alias("snapshot_id")
    )
    staged = _stage_silver_snapshot(
        snapshot, artifacts, report, manifest, report.conformed.quarantine
    )
    facts = region_facts(artifacts)
    # Everything the later steps need from the subset, then let the (large)
    # artifact frames go: they're on disk now, and holding them through graph
    # construction is what pushes peak memory past the ~3 GB budget.
    stops = subset.stops
    service_days = subset.service_days
    artifact_row_counts = {name: df.height for name, df in artifacts.items()}
    del subset, artifacts

    graph: TransitGraph | None = None
    try:
        graph = build_transit_graph(tables, stops, service_days)
    except Exception:
        logger.exception("graph construction failed for snapshot %s", snapshot.version)

    suitability = assess(report.checks, facts, graph)
    write_suitability(staged, suitability)
    silver_path = _publish(SilverLayout(), staged, snapshot.version)

    graph_path: Path | None = None
    graph_row_counts: dict[str, int] | None = None
    network = suitability["network_construction"]
    if graph is not None and network["status"] == "unsuitable":
        logger.error(
            "snapshot %s: graph not published, unsuitable for network construction: %s",
            snapshot.version,
            network["reasons"],
        )
    elif graph is not None:
        try:
            graph_path = _write_graph_snapshot(snapshot, graph, report, manifest, suitability)
            graph_row_counts = {name: df.height for name, df in graph.artifacts().items()}
        except Exception:
            logger.exception("publishing the graph failed for snapshot %s", snapshot.version)
    diagnostics_path = write_diagnostics(snapshot, report, manifest, suitability)

    return TransformResult(
        snapshot=snapshot,
        validation=report,
        silver_path=silver_path,
        artifact_row_counts=artifact_row_counts,
        graph_path=graph_path,
        graph_row_counts=graph_row_counts,
        diagnostics_path=diagnostics_path,
        suitability=suitability,
    )
