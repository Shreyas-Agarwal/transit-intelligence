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
3. Build the national Silver tables (`national.py`, `partitions.py`): every stop, route, trip and
   service, and `stop_times` written a trip bucket at a time. There is no region and no subset
   (contract 4). Publication happens after step 4, so the output carries `suitability.json`.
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
import shutil
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .contract import typed
from .diagnostics import build_manifest, write_diagnostics, write_suitability
from .graph import TransitGraph, build_transit_graph
from .identity import StationAliases, build_identity_map, load_station_aliases
from .ids import KeyCollisionError
from .national import SERVICE_DAYS_DIR, build_routes, build_stops, write_service_days
from .partitions import N_BUCKETS, bucket_path, read_buckets, typed_buckets
from .patterns import PatternBuilder, station_layer
from .reliability import REJECT_LIMITS, Check, Severity, mark_frame, reference_ids
from .runlog import memory_note
from .silver_paths import SilverLayout, graph_root
from .snapshots import Snapshot
from .source import source_id
from .stations import build_stations
from .suitability import (
    BROKEN_TRIP_SHARE,
    HUB_COUNT,
    STATION_DEFECT_SHARE,
    UNRESOLVED_EVENT_SHARE,
    UNTIMED_EVENT_SHARE,
    FactsCollector,
    assess,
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
        "source_id": source_id(),
        "stop_times_buckets": N_BUCKETS,
        "polars_version": pl.__version__,
        "warnings": [str(w) for w in report.warnings],
        **extra,
    }
    (directory / "contract.json").write_text(json.dumps(payload, indent=2, sort_keys=True))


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
        "source_id": source_id(),
        "stop_times_buckets": N_BUCKETS,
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


@dataclass
class _Staged:
    path: Path
    patterns: dict[str, int]
    stops: pl.DataFrame
    service_days: pl.LazyFrame | None
    facts: FactsCollector
    row_counts: dict[str, int]


def _stage_national(
    snapshot: Snapshot, report: ValidationReport, aliases: StationAliases
) -> _Staged:
    """Writes the national Silver tables to staging, one at a time so that none but the small
    ones are held together. `stop_times` goes a trip bucket at a time."""
    conformed = report.conformed
    assert conformed is not None
    tables = conformed.tables
    staging = SilverLayout().staging_dir(snapshot.version)
    shutil.rmtree(staging, ignore_errors=True)
    (staging / "stop_times").mkdir(parents=True)
    ids = reference_ids(conformed)
    counts: dict[str, int] = {}

    def write(name: str, df: pl.DataFrame) -> pl.DataFrame:
        df.write_parquet(staging / f"{name}.parquet")
        counts[name] = df.height
        return df

    logger.info("writing the small national tables%s", memory_note())
    stops = write("stops", mark_frame("stops", build_stops(tables, aliases), ids, conformed))
    write("stations", build_stations(stops))
    routes = write("routes", mark_frame("routes", build_routes(tables), ids, conformed))
    write("identity_map", build_identity_map(stops, routes).with_columns(
        pl.lit(snapshot.version).alias("snapshot_id")
    ))  # fmt: skip
    for name, source in (("agencies", "agency"), ("calendar", "calendar"),
                         ("frequencies", "frequencies")):  # fmt: skip
        if source in tables:
            write(name, typed(source, tables[source]).collect(engine="streaming"))
    if "calendar_dates" in tables:
        path = staging / "calendar_dates.parquet"
        typed("calendar_dates", tables["calendar_dates"]).sink_parquet(path)
        counts["calendar_dates"] = int(pl.scan_parquet(path).select(pl.len()).collect().item())

    logger.info("writing trips%s", memory_note())
    trips = mark_frame(
        "trips", typed("trips", tables["trips"]).collect(engine="streaming"), ids, conformed
    )
    trips.write_parquet(staging / "trips.parquet")
    counts["trips"] = trips.height
    facts = FactsCollector(stops, conformed.broken_trips)
    trip_states = trips.select(
        [c for c in ("sequence_state", "calendar_state") if c in trips.columns]
    )
    del trips

    logger.info("writing stop_times in %d buckets%s", N_BUCKETS, memory_note())
    builder = PatternBuilder(source_id())
    (staging / "trip_times").mkdir()
    for bucket, rows in typed_buckets(tables["stop_times"]):
        rows = mark_frame("stop_times", rows, ids, conformed)
        facts.add(rows)
        rows.write_parquet(bucket_path(staging, bucket))
        trip_times = builder.add_bucket(rows)
        trip_times.write_parquet(staging / "trip_times" / f"bucket={bucket:02d}.parquet")
        counts["trip_times"] = counts.get("trip_times", 0) + trip_times.height
        counts["stop_times"] = counts.get("stop_times", 0) + rows.height
        del rows
    facts.set_trips(trip_states)
    logger.info("writing patterns%s", memory_note())
    patterns, pattern_stops = builder.tables()
    patterns, station_patterns, station_pattern_stops = station_layer(
        patterns, pattern_stops, stops, source_id()
    )
    write("patterns", patterns)
    write("pattern_stops", pattern_stops)
    write("station_patterns", station_patterns)
    write("station_pattern_stops", station_pattern_stops)
    summary = {
        "patterns": patterns.height,
        "station_patterns": station_patterns.height,
        "trips_with_pattern": builder.trips,
        "trips_without_pattern": builder.trips_without_pattern,
    }
    del patterns, pattern_stops, station_patterns, station_pattern_stops

    logger.info("writing service_days%s", memory_note())
    service_day_rows = write_service_days(tables, staging)
    service_days = None
    if service_day_rows is not None:
        counts["service_days"] = service_day_rows
        service_days = pl.scan_parquet(staging / SERVICE_DAYS_DIR / "part=*.parquet")

    if conformed.quarantine:
        (staging / "quarantine").mkdir(exist_ok=True)
        for name, df in conformed.quarantine.items():
            df.write_parquet(staging / "quarantine" / f"{name}.parquet")
    return _Staged(staging, summary, stops, service_days, facts, counts)


def transform_snapshot(snapshot: Snapshot) -> TransformResult:
    """Transforms one Bronze snapshot into one transformed snapshot."""
    report = validate_snapshot(snapshot.version, _load_tables(snapshot))
    aliases = load_station_aliases(snapshot.version)
    manifest = build_manifest(snapshot, report, _config(aliases))

    staged: _Staged | None = None
    if report.passed and report.conformed is not None:
        try:
            staged = _stage_national(snapshot, report, aliases)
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
    if staged is None or report.conformed is None:
        diagnostics_path = write_diagnostics(snapshot, report, manifest)
        return TransformResult(
            snapshot=snapshot,
            validation=report,
            silver_path=None,
            artifact_row_counts=None,
            diagnostics_path=diagnostics_path,
        )

    tables = report.conformed.tables
    facts = staged.facts.finish(staged.stops)
    artifact_row_counts = staged.row_counts

    logger.info("building the graph%s", memory_note())
    graph: TransitGraph | None = None
    try:
        graph = build_transit_graph(
            tables, staged.stops, staged.service_days, read_buckets(staged.path)
        )
    except Exception:
        logger.exception("graph construction failed for snapshot %s", snapshot.version)

    logger.info("assessing and publishing%s", memory_note())
    suitability = assess(report.checks, facts, graph)
    _write_meta(
        staged.path,
        manifest,
        report,
        row_counts=artifact_row_counts,
        patterns=staged.patterns,
        quarantined_rows={name: df.height for name, df in report.conformed.quarantine.items()},
    )
    write_suitability(staged.path, suitability)
    silver_path = _publish(SilverLayout(), staged.path, snapshot.version)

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
