"""Persisted, queryable diagnostics and version stamps (ADR 0016 section 6).

Every run writes `data/silver/diagnostics/<snapshot_id>/`, rejected snapshots
included: `checks.parquet` (one row per check), `records.parquet` (provenance
for affected records, capped per check), `manifest.json` and, for accepted
snapshots, `suitability.json`.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from .contract import CONTRACT_VERSION, TRANSFORM_VERSION
from .silver_paths import SilverLayout, silver_root
from .snapshots import Snapshot
from .validate import ValidationReport

CHECKS_SCHEMA = {
    "snapshot_id": pl.String,
    "check_id": pl.String,
    "severity": pl.String,
    "table": pl.String,
    "field": pl.String,
    "defect": pl.String,
    "disposition": pl.String,
    "affected_count": pl.Int64,
    "total_count": pl.Int64,
    "ratio": pl.Float64,
    "reject_limit": pl.Float64,
    "note": pl.String,
}
RECORDS_SCHEMA = {
    "check_id": pl.String,
    "source_file": pl.String,
    "source_key": pl.String,
    "original_value": pl.String,
}


def diagnostics_root() -> Path:
    """`data/silver/diagnostics`, beside the static output, overridable with
    `GTFS_S_SILVER_DIAGNOSTICS_DIR`."""
    override = os.environ.get("GTFS_S_SILVER_DIAGNOSTICS_DIR")
    return Path(override) if override else silver_root().parent / "diagnostics"


def _git_commit() -> str | None:
    try:
        done = subprocess.run(
            ["git", "describe", "--always", "--dirty"],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def _input_hash(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.glob("*.parquet")):
        with path.open("rb") as f:
            digest.update(f"{path.name}:{hashlib.file_digest(f, 'sha256').hexdigest()}\n".encode())
    return digest.hexdigest()


def _source_feed_version(snapshot: Snapshot) -> str | None:
    path = snapshot.path / "feed_info.parquet"
    if not path.exists():
        return None
    info = pl.read_parquet(path)
    if "feed_version" not in info.columns or info.is_empty():
        return None
    value = info["feed_version"][0]
    return None if value is None else str(value)


def build_manifest(
    snapshot: Snapshot, report: ValidationReport, config: dict[str, object]
) -> dict[str, object]:
    conservation = report.conformed.conservation if report.conformed else {}
    return {
        "snapshot_id": snapshot.version,
        "source_feed_version": _source_feed_version(snapshot),
        "contract_version": CONTRACT_VERSION,
        "transform_version": TRANSFORM_VERSION,
        "code_commit": _git_commit(),
        "input_sha256": _input_hash(snapshot.path),
        "config_sha256": hashlib.sha256(
            json.dumps(config, sort_keys=True, default=str).encode()
        ).hexdigest(),
        "outcome": "accepted" if report.passed else "rejected",
        "conservation": conservation,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def checks_frame(snapshot_id: str, report: ValidationReport) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "snapshot_id": snapshot_id,
                "check_id": c.check_id,
                "severity": c.severity.value,
                "table": c.table,
                "field": c.field,
                "defect": c.defect,
                "disposition": c.disposition,
                "affected_count": c.affected,
                "total_count": c.total,
                "ratio": c.ratio,
                "reject_limit": c.reject_limit,
                "note": c.note,
            }
            for c in report.checks
        ],
        schema=CHECKS_SCHEMA,
    )


def write_diagnostics(
    snapshot: Snapshot,
    report: ValidationReport,
    manifest: dict[str, object],
    suitability: dict[str, dict[str, object]] | None = None,
) -> Path:
    layout = SilverLayout(diagnostics_root())
    staging = layout.staging_dir(snapshot.version)
    staging.mkdir(parents=True, exist_ok=True)
    checks_frame(snapshot.version, report).write_parquet(staging / "checks.parquet")
    records = report.conformed.records if report.conformed else []
    frame = pl.concat(records) if records else pl.DataFrame(schema=RECORDS_SCHEMA)
    frame.write_parquet(staging / "records.parquet")
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    if suitability is not None:
        write_suitability(staging, suitability)
    return layout.publish(staging, snapshot.version)


def write_suitability(directory: Path, suitability: dict[str, dict[str, object]]) -> None:
    (directory / "suitability.json").write_text(json.dumps(suitability, indent=2, sort_keys=True))
