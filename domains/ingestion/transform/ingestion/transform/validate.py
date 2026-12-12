"""Tier 2 content validation (`docs/design/gtfs-static-auto-downloader.md` §6)
under the reliability model of ADR 0016.

Two stages. **Structure** (tables, columns, row-count sanity) is absolute: any
failure rejects the snapshot. **Content** is judged by `reliability.conform`,
which quarantines, marks and counts, and rejects only above a per-field limit.
The conformed tables are returned with the report, so the transformation acts on
exactly what was validated.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from .reliability import Check, Conformed, Severity, conform
from .tables import Tables, as_lazy

REQUIRED_TABLES = ("stops", "routes", "trips", "stop_times")

REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "stops": ("stop_id", "stop_name", "stop_lat", "stop_lon"),
    "routes": ("route_id",),
    "trips": ("trip_id", "route_id"),
    "stop_times": ("trip_id", "stop_id", "stop_sequence"),
    # Optional tables: if present, these columns are what the model relies on.
    "calendar": ("service_id", "start_date", "end_date"),
    "calendar_dates": ("service_id", "date", "exception_type"),
    "frequencies": ("trip_id", "start_time", "end_time", "headway_secs"),
    "transfers": ("from_stop_id", "to_stop_id"),
}

# ADR 0011's documented order-of-magnitude row counts (nationwide feed),
# bounded to roughly 10x either side — "a sane order of magnitude", not just
# `> 0`.
ROW_COUNT_RANGE: dict[str, tuple[int, int]] = {
    "stops": (10_000, 1_000_000),
    "routes": (500, 50_000),
    "trips": (100_000, 10_000_000),
    "stop_times": (1_000_000, 100_000_000),
}


@dataclass
class ValidationReport:
    snapshot_version: str
    checks: list[Check] = field(default_factory=list)
    # None when the structure is too broken to examine the content.
    conformed: Conformed | None = None

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if c.severity == Severity.FATAL]

    @property
    def warnings(self) -> list[Check]:
        """Defects that were tolerated. Surfaced so tolerance is never silent."""
        return [c for c in self.checks if c.severity in (Severity.WARNING, Severity.ERROR)]

    @property
    def passed(self) -> bool:
        return not self.failures


class ValidationFailed(Exception):
    def __init__(self, report: ValidationReport) -> None:
        self.report = report
        details = "\n".join(f"  - {f}" for f in report.failures)
        super().__init__(f"snapshot {report.snapshot_version} failed validation:\n{details}")


def _rejected(table: str, field_: str, defect: str, note: str, affected: int = 1) -> Check:
    return Check(
        table, field_, defect, "rejected", affected, affected, severity=Severity.FATAL, note=note
    )


def _check_structure(tables: dict[str, pl.LazyFrame]) -> list[Check]:
    checks = [
        _rejected(t, "table", "missing", "required table")
        for t in REQUIRED_TABLES
        if t not in tables
    ]
    for table, lf in tables.items():
        names = lf.collect_schema().names()
        checks += [
            _rejected(table, column, "missing_column", "required column")
            for column in REQUIRED_COLUMNS.get(table, ())
            if column not in names
        ]
        rows = int(lf.select(pl.len()).collect(engine="streaming").item())
        if table in REQUIRED_TABLES and rows == 0:
            checks.append(_rejected(table, "table", "empty", "required table"))
        elif table in ROW_COUNT_RANGE:
            low, high = ROW_COUNT_RANGE[table]
            if not low <= rows <= high:
                checks.append(
                    _rejected(
                        table,
                        "rows",
                        "out_of_range",
                        f"outside [{low}, {high}] (ADR 0011 order-of-magnitude bound)",
                        rows,
                    )
                )
    return checks


def validate_snapshot(snapshot_version: str, tables: Tables) -> ValidationReport:
    """Runs every check against the given tables (keyed by GTFS file stem). A
    failed report is returned, not raised; callers decide what it means."""
    report = ValidationReport(snapshot_version=snapshot_version)
    lazy = as_lazy(tables)
    report.checks = _check_structure(lazy)
    if report.passed:
        report.conformed = conform(lazy)
        report.checks += report.conformed.checks
    return report
