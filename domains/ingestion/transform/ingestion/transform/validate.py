"""Design doc Tier 2 content-level validation
(`docs/design/gtfs-static-auto-downloader.md` §6), run with Polars directly —
no DuckDB, no SQLMesh. Checks the archive-level (Tier 1, Rust) checks
deliberately don't: required columns, row-count sanity, referential
integrity.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from .contract import MAX_QUARANTINE_RATIO, analyze
from .tables import Tables, as_lazy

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

# (table, column) that must be unique — an ambiguous key corrupts every join.
UNIQUE_KEYS: tuple[tuple[str, str], ...] = (
    ("stops", "stop_id"),
    ("routes", "route_id"),
    ("trips", "trip_id"),
)

# ADR 0011's documented order-of-magnitude row counts (nationwide feed),
# bounded to roughly 10x either side — "a sane order of magnitude", not just
# `> 0`.
ROW_COUNT_RANGE: dict[str, tuple[int, int]] = {
    "stops": (10_000, 1_000_000),
    "routes": (500, 50_000),
    "trips": (100_000, 10_000_000),
    "stop_times": (1_000_000, 100_000_000),
}

# Links that real feeds routinely get slightly wrong. Dangling rows here are
# ignored at use and reported as warnings — they never reject a snapshot.
# (child_table, child_column, parent_table, parent_column)
SOFT_REFERENTIAL_INTEGRITY: tuple[tuple[str, str, str, str], ...] = (
    ("transfers", "from_stop_id", "stops", "stop_id"),
    ("transfers", "to_stop_id", "stops", "stop_id"),
    ("frequencies", "trip_id", "trips", "trip_id"),
)

# (child_table, child_column, parent_table, parent_column)
REFERENTIAL_INTEGRITY: tuple[tuple[str, str, str, str], ...] = (
    ("trips", "route_id", "routes", "route_id"),
    ("stop_times", "trip_id", "trips", "trip_id"),
    ("stop_times", "stop_id", "stops", "stop_id"),
)


@dataclass
class CheckFailure:
    table: str
    check: str
    detail: str

    def __str__(self) -> str:
        return f"{self.table}.{self.check}: {self.detail}"


@dataclass
class ValidationReport:
    snapshot_version: str
    failures: list[CheckFailure] = field(default_factory=list)
    # Defects that were tolerated (quarantined / nulled / ignored). Surfaced so
    # tolerance is never silent.
    warnings: list[CheckFailure] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures

    def add(self, table: str, check: str, detail: str) -> None:
        self.failures.append(CheckFailure(table, check, detail))

    def warn(self, table: str, check: str, detail: str) -> None:
        self.warnings.append(CheckFailure(table, check, detail))


class ValidationFailed(Exception):
    def __init__(self, report: ValidationReport) -> None:
        self.report = report
        details = "\n".join(f"  - {f}" for f in report.failures)
        super().__init__(f"snapshot {report.snapshot_version} failed validation:\n{details}")


def _check_table(table: str, lf: pl.LazyFrame, report: ValidationReport) -> None:
    """Required columns, not-null and row-count range in one streaming pass
    over the table (only the required columns are read)."""
    names = lf.collect_schema().names()
    required = REQUIRED_COLUMNS.get(table, ())

    missing = [c for c in required if c not in names]
    if missing:
        report.add(table, "required_columns", f"missing column(s): {missing}")

    present = [c for c in required if c in names]
    stats = lf.select(
        pl.len().alias("__rows"), *[pl.col(c).null_count().alias(c) for c in present]
    ).collect(engine="streaming")

    for col in present:
        null_count = stats[col][0]
        if null_count:
            report.add(table, "not_null", f"{col} has {null_count} null value(s)")

    bounds = ROW_COUNT_RANGE.get(table)
    if bounds is not None:
        min_rows, max_rows = bounds
        rows = stats["__rows"][0]
        if not (min_rows <= rows <= max_rows):
            report.add(
                table,
                "row_count_range",
                f"{rows} rows outside expected [{min_rows}, {max_rows}] "
                "(ADR 0011 order-of-magnitude bound)",
            )


def _check_unique_keys(tables: dict[str, pl.LazyFrame], report: ValidationReport) -> None:
    for table, col in UNIQUE_KEYS:
        lf = tables.get(table)
        if lf is None or col not in lf.collect_schema().names():
            continue
        total, distinct = (
            lf.select(pl.len().alias("n"), pl.col(col).n_unique().alias("u"))
            .collect(engine="streaming")
            .row(0)
        )
        if distinct != total:
            report.add(table, "unique_key", f"{total - distinct} duplicate {col} value(s)")


def _check_parse(table: str, lf: pl.LazyFrame, report: ValidationReport) -> None:
    """Contract tolerance: a few unparseable rows are quarantined (warning); too
    many reject the snapshot. Unparseable optional values are nulled (warning)."""
    parsed = analyze(table, lf)
    if parsed is None:
        return
    if parsed.quarantined_rows:
        ratio = parsed.quarantined_rows / max(parsed.rows, 1)
        detail = (
            f"{parsed.quarantined_rows} of {parsed.rows} row(s) have an unparseable required value"
        )
        if ratio > MAX_QUARANTINE_RATIO:
            report.add(table, "type_parse", f"{detail} ({ratio:.4%} > {MAX_QUARANTINE_RATIO:.2%})")
        else:
            report.warn(table, "quarantined_rows", f"{detail}; excluded from Silver")
    for col, count in parsed.nulled_values.items():
        report.warn(
            table, "unparseable_value", f"{col}: {count} value(s) could not be parsed; set to null"
        )


def _soft_referential_integrity(tables: dict[str, pl.LazyFrame], report: ValidationReport) -> None:
    for child_table, child_col, parent_table, parent_col in SOFT_REFERENTIAL_INTEGRITY:
        child, parent = tables.get(child_table), tables.get(parent_table)
        if child is None or parent is None:
            continue
        if (
            child_col not in child.collect_schema().names()
            or parent_col not in parent.collect_schema().names()
        ):
            continue
        orphans = (
            child.select(pl.col(child_col))
            .drop_nulls()
            .join(
                parent.select(pl.col(parent_col).alias(child_col)).unique(),
                on=child_col,
                how="anti",
            )
            .select(pl.len())
            .collect(engine="streaming")
            .item()
        )
        if orphans:
            report.warn(
                child_table,
                "dangling_reference",
                f"{orphans} {child_col} value(s) not found in {parent_table}.{parent_col}; ignored",
            )


def _service_coverage(tables: dict[str, pl.LazyFrame], report: ValidationReport) -> None:
    """Trips whose service has no calendar information can't be scheduled."""
    trips, cal, cal_dates = (
        tables.get("trips"),
        tables.get("calendar"),
        tables.get("calendar_dates"),
    )
    if trips is None or "service_id" not in trips.collect_schema().names():
        return
    known = [
        t.select("service_id")
        for t in (cal, cal_dates)
        if t is not None and "service_id" in t.collect_schema().names()
    ]
    if not known:
        return
    missing = (
        trips.select("service_id")
        .drop_nulls()
        .unique()
        .join(pl.concat(known).unique(), on="service_id", how="anti")
        .select(pl.len())
        .collect(engine="streaming")
        .item()
    )
    if missing:
        report.warn(
            "trips",
            "service_without_calendar",
            f"{missing} service_id(s) have no calendar or calendar_dates entry; no schedule",
        )


def _check_referential_integrity(tables: dict[str, pl.LazyFrame], report: ValidationReport) -> None:
    for child_table, child_col, parent_table, parent_col in REFERENTIAL_INTEGRITY:
        child = tables.get(child_table)
        parent = tables.get(parent_table)
        if child is None or parent is None:
            continue
        if (
            child_col not in child.collect_schema().names()
            or parent_col not in parent.collect_schema().names()
        ):
            continue  # already reported by _check_table

        orphans = (
            child.select(pl.col(child_col))
            .drop_nulls()
            .join(
                parent.select(pl.col(parent_col).alias(child_col)).unique(),
                on=child_col,
                how="anti",
            )
            .select(pl.len())
            .collect(engine="streaming")
            .item()
        )
        if orphans:
            report.add(
                child_table,
                "referential_integrity",
                f"{orphans} {child_col} value(s) not found in {parent_table}.{parent_col}",
            )


def validate_snapshot(snapshot_version: str, tables: Tables) -> ValidationReport:
    """Runs every Tier 2 check against the given tables (keyed by GTFS file
    stem, e.g. `"stops"`, `"stop_times"`) and returns a report — never raises;
    callers decide what a failed report means for their run (see `pipeline.py`
    and `run.py`).
    """
    report = ValidationReport(snapshot_version=snapshot_version)

    lazy = as_lazy(tables)
    for table, lf in lazy.items():
        _check_table(table, lf, report)
        _check_parse(table, lf, report)

    _check_unique_keys(lazy, report)
    _check_referential_integrity(lazy, report)
    _soft_referential_integrity(lazy, report)
    _service_coverage(lazy, report)

    return report
