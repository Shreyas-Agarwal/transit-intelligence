"""The one transformation pipeline, run identically regardless of which
`snapshot_iterator` (see `snapshots.py`) supplied the snapshot.

`transform_snapshot` has no knowledge of execution modes, loading, SCD Type 2
persistence, PostgreSQL, or any other downstream consumer. Its sole
responsibility is to turn one Bronze snapshot into one transformed (Silver)
snapshot:

1. Load every Parquet table the Bronze snapshot actually contains.
2. Validate them (Tier 2 checks — `validate.py`). A failing snapshot stops
   here: no Silver output is written for it, mirroring the Bronze downloader's
   own "never publish something broken" invariant.
3. Derive the Zurich operational subset (ADR 0011 — `subset.py`) and publish
   it to `data/silver/static/<version>/`, advancing `latest` (`silver_paths.py`).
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
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from .contract import CONTRACT, CONTRACT_VERSION, quarantined
from .graph import TransitGraph, build_transit_graph
from .silver_paths import SilverLayout, graph_root
from .snapshots import Snapshot
from .subset import ZurichConfig, build_zurich_subset
from .validate import ValidationReport, validate_snapshot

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
    directory: Path, snapshot: Snapshot, report: ValidationReport, **extra: object
) -> None:
    """`contract.json`: which contract produced these files, from what, and every
    defect that was tolerated to produce them — so a consumer (or the realtime
    join) can check compatibility and a human can see what was quarantined."""
    payload = {
        "contract_version": CONTRACT_VERSION,
        "snapshot_version": snapshot.version,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "boundary": asdict(ZurichConfig()),
        "warnings": [str(w) for w in report.warnings],
        **extra,
    }
    (directory / "contract.json").write_text(json.dumps(payload, indent=2, sort_keys=True))


def _write_silver_snapshot(
    snapshot: Snapshot,
    artifacts: dict[str, pl.DataFrame],
    report: ValidationReport,
    quarantine: dict[str, pl.DataFrame],
) -> Path:
    layout = SilverLayout()
    staging_dir = layout.staging_dir(snapshot.version)
    staging_dir.mkdir(parents=True, exist_ok=True)

    for name, df in artifacts.items():
        df.write_parquet(staging_dir / f"{name}.parquet")

    if quarantine:
        (staging_dir / "quarantine").mkdir(exist_ok=True)
        for name, df in quarantine.items():
            df.write_parquet(staging_dir / "quarantine" / f"{name}.parquet")

    _write_meta(
        staging_dir,
        snapshot,
        report,
        row_counts={name: df.height for name, df in artifacts.items()},
        quarantined_rows={name: df.height for name, df in quarantine.items()},
    )
    final_dir = layout.publish(staging_dir, snapshot.version)
    layout.advance_latest_if_newer(snapshot.version)
    return final_dir


def _write_graph_snapshot(
    snapshot: Snapshot, graph: TransitGraph, report: ValidationReport
) -> Path:
    layout = SilverLayout(graph_root())
    staging_dir = layout.staging_dir(snapshot.version)
    staging_dir.mkdir(parents=True, exist_ok=True)

    artifacts = graph.artifacts()
    for name, df in artifacts.items():
        df.write_parquet(staging_dir / f"{name}.parquet")
    _write_meta(
        staging_dir,
        snapshot,
        report,
        row_counts={name: df.height for name, df in artifacts.items()},
        diagnostics=graph.diagnostics,
    )

    # Only reached once every file above is written — `publish` never sees a
    # half-written staging dir, so `latest` never advances to one either.
    final_dir = layout.publish(staging_dir, snapshot.version)
    layout.advance_latest_if_newer(snapshot.version)
    return final_dir


def transform_snapshot(snapshot: Snapshot) -> TransformResult:
    """Transforms one Bronze snapshot into one transformed snapshot."""
    tables = _load_tables(snapshot)
    report = validate_snapshot(snapshot.version, tables)

    if not report.passed:
        return TransformResult(
            snapshot=snapshot, validation=report, silver_path=None, artifact_row_counts=None
        )

    # Rows excluded by the contract (unparseable required values) are kept, raw,
    # for inspection; `validate_snapshot` already rejected a snapshot with too many.
    quarantine = {
        name: rows
        for name in CONTRACT
        if name in tables and (rows := quarantined(name, tables[name])).height
    }
    # The subset and graph stages are handed the *raw* tables and type what
    # they need after filtering (see `subset.py`, `graph.py`).
    subset = build_zurich_subset(tables)
    artifacts = subset.artifacts()
    silver_path = _write_silver_snapshot(snapshot, artifacts, report, quarantine)
    # Everything the later steps need from the subset, then let the (large)
    # artifact frames go: they're on disk now, and holding them through graph
    # construction is what pushes peak memory past the ~3 GB budget.
    stops = subset.stops
    service_days = subset.service_days
    artifact_row_counts = {name: df.height for name, df in artifacts.items()}
    del subset, artifacts

    graph_path: Path | None = None
    graph_row_counts: dict[str, int] | None = None
    try:
        graph = build_transit_graph(tables, stops, service_days)
        graph_path = _write_graph_snapshot(snapshot, graph, report)
        graph_row_counts = {name: df.height for name, df in graph.artifacts().items()}
    except Exception:
        logger.exception(
            "graph construction failed for snapshot %s; static Silver output at %s is unaffected",
            snapshot.version,
            silver_path,
        )

    return TransformResult(
        snapshot=snapshot,
        validation=report,
        silver_path=silver_path,
        artifact_row_counts=artifact_row_counts,
        graph_path=graph_path,
        graph_row_counts=graph_row_counts,
    )
