"""Silver reliability model (ADR 0016): what is wrong with a snapshot, and what
is done about it.

`conform` is the single place where rows are removed, marked or reported. It
counts every defect with the same expression it acts on, so the diagnostics can
never disagree with the data:

* **invalid entity** (no identifier) -> the row is quarantined;
* **unusable attribute** -> the row is kept, the value nulled;
* **unresolved reference** -> the row is kept and the relationship marked;
* **broken sequence or set** -> the whole trip or service is isolated or marked.

For every row-preserving table,
`rows_bronze == rows_conformed + rows_quarantined + rows_deduplicated`.

Limits are per table and field. A check above its limit is `fatal` and rejects
the snapshot.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum

import polars as pl

from .contract import CONTRACT, Column, clean, invalid, is_untyped, missing

SCAN_CHUNK_ROWS = 5_000_000
SEQUENCE_BUCKETS = 16
RECORDS_PER_CHECK = 1_000
QUARANTINE_SAMPLE_ROWS = 10_000


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"  # a tolerated defect in a critical field
    FATAL = "fatal"


# (table, field) -> share above which the snapshot is rejected. The share is of
# rows, except `stop_times.stop_sequence` (of trips) and calendar rows (of
# services). ADR 0016 section 3.
REJECT_LIMITS: dict[tuple[str, str], float] = {
    ("stops", "stop_id"): 0.0001,
    ("routes", "route_id"): 0.0001,
    ("trips", "trip_id"): 0.0001,
    ("stop_times", "trip_id"): 0.0001,
    ("stop_times", "stop_id"): 0.001,
    ("stop_times", "stop_sequence"): 0.001,
    ("trips", "route_id"): 0.001,
    ("trips", "service_id"): 0.01,
    ("stops", "stop_lat"): 0.005,
    ("stops", "stop_lon"): 0.005,
    ("stops", "stop_name"): 0.01,
    ("stop_times", "arrival_time"): 0.005,
    ("stop_times", "departure_time"): 0.005,
    ("calendar", "row"): 0.001,
    ("calendar_dates", "row"): 0.001,
    ("frequencies", "row"): 0.001,
}

# table -> identifier column whose absence makes a row unusable.
IDENTIFIERS: dict[str, str] = {
    "stops": "stop_id",
    "routes": "route_id",
    "trips": "trip_id",
    "stop_times": "trip_id",
    "calendar": "service_id",
    "calendar_dates": "service_id",
    "frequencies": "trip_id",
}
# Tables whose rows are also quarantined when a required value is unusable: a
# half-specified calendar or frequency means nothing.
ALL_OR_NOTHING = ("calendar", "calendar_dates", "frequencies")
PRIMARY_KEYS: dict[str, str] = {"stops": "stop_id", "routes": "route_id", "trips": "trip_id"}
RECORD_KEYS: dict[str, tuple[str, ...]] = {
    "stops": ("stop_id",),
    "routes": ("route_id",),
    "trips": ("trip_id",),
    "stop_times": ("trip_id", "stop_sequence"),
    "calendar": ("service_id",),
    "calendar_dates": ("service_id", "date"),
    "frequencies": ("trip_id",),
    "transfers": ("from_stop_id", "to_stop_id"),
}

# (child, column, parents, parent column, report blank values too)
REFERENCES: tuple[tuple[str, str, tuple[str, ...], str, bool], ...] = (
    ("stop_times", "trip_id", ("trips",), "trip_id", False),  # blank: quarantined
    ("stop_times", "stop_id", ("stops",), "stop_id", True),
    ("trips", "route_id", ("routes",), "route_id", True),
    ("trips", "service_id", ("calendar", "calendar_dates"), "service_id", True),
    ("routes", "agency_id", ("agency",), "agency_id", False),
    ("stops", "parent_station", ("stops",), "stop_id", False),
    ("transfers", "from_stop_id", ("stops",), "stop_id", False),
    ("transfers", "to_stop_id", ("stops",), "stop_id", False),
    ("frequencies", "trip_id", ("trips",), "trip_id", False),
)

# Columns the pipeline understands. Anything else is preserved and reported.
KNOWN_COLUMNS: dict[str, frozenset[str]] = {
    table: frozenset(columns.split())
    for table, columns in {
        "agency": "agency_id agency_name agency_url agency_timezone agency_lang agency_phone "
        "agency_fare_url agency_email",
        "stops": "stop_id stop_code stop_name stop_desc stop_lat stop_lon zone_id stop_url "
        "location_type parent_station stop_timezone wheelchair_boarding level_id platform_code "
        "didok",
        "routes": "route_id agency_id route_short_name route_long_name route_desc route_type "
        "route_url route_color route_text_color route_sort_order",
        "trips": "route_id service_id trip_id trip_headsign trip_short_name direction_id "
        "block_id shape_id wheelchair_accessible bikes_allowed",
        "stop_times": "trip_id arrival_time departure_time stop_id stop_sequence stop_headsign "
        "pickup_type drop_off_type shape_dist_traveled timepoint",
        "calendar": "service_id monday tuesday wednesday thursday friday saturday sunday "
        "start_date end_date",
        "calendar_dates": "service_id date exception_type",
        "frequencies": "trip_id start_time end_time headway_secs exact_times",
        "transfers": "from_stop_id to_stop_id from_route_id to_route_id from_trip_id to_trip_id "
        "transfer_type min_transfer_time",
        "feed_info": "feed_publisher_name feed_publisher_url feed_lang default_lang "
        "feed_start_date feed_end_date feed_version feed_contact_email feed_contact_url",
    }.items()
}

# Names the pipeline writes. A source column with one of these names is kept as
# `src_<name>`, so it can never be mistaken for a derived value.
RESERVED_COLUMNS = frozenset(
    "station_id station_key stop_key station_id_basis source_station_id geographic_scope "
    "network_relation location_state mode line_key edge_key arrival_secs departure_secs "
    "start_secs end_secs trip_id_state stop_id_state route_id_state service_id_state "
    "agency_id_state parent_station_state sequence_state calendar_state".split()
)


@dataclass(frozen=True)
class Check:
    table: str
    field: str
    defect: str
    # quarantined | deduplicated | nulled | marked | isolated | preserved | rejected
    disposition: str
    affected: int
    total: int
    severity: Severity = Severity.WARNING
    reject_limit: float | None = None
    note: str = ""

    @property
    def check_id(self) -> str:
        return f"{self.table}.{self.field}.{self.defect}"

    @property
    def ratio(self) -> float:
        return self.affected / self.total if self.total else 0.0

    def __str__(self) -> str:
        detail = f"{self.affected} of {self.total} ({self.ratio:.4%}) {self.disposition}"
        if self.severity == Severity.FATAL and self.reject_limit is not None:
            detail += f", above the {self.reject_limit:.2%} limit"
        return f"{self.check_id}: {detail}{'; ' + self.note if self.note else ''}"


@dataclass
class Conformed:
    """A snapshot with invalid entities set aside and every defect counted."""

    tables: dict[str, pl.LazyFrame]
    checks: list[Check] = field(default_factory=list)
    records: list[pl.DataFrame] = field(default_factory=list)
    # table -> raw quarantined rows (first `QUARANTINE_SAMPLE_ROWS`).
    quarantine: dict[str, pl.DataFrame] = field(default_factory=dict)
    broken_trips: pl.DataFrame = field(
        default_factory=lambda: pl.DataFrame(schema={"trip_id": pl.String})
    )
    incomplete_services: pl.DataFrame = field(
        default_factory=lambda: pl.DataFrame(schema={"service_id": pl.String})
    )
    conservation: dict[str, dict[str, int]] = field(default_factory=dict)


def broken_trips(rows: pl.DataFrame) -> pl.DataFrame:
    """`trip_id`s whose stop order can't be trusted: an unusable
    `stop_sequence`, or one sequence number naming two different stops. `rows`
    must hold whole trips, with `stop_sequence` already typed."""
    conflicting = pl.col("stop_id").n_unique().over("trip_id", "stop_sequence") > 1
    return rows.filter(pl.col("stop_sequence").is_null() | conflicting).select("trip_id").unique()


def _count(lf: pl.LazyFrame, exprs: dict[str, pl.Expr], rows: int) -> dict[str, int]:
    """Number of rows matching each expression, over every row, in chunks
    (parsing ~50M `stop_times` rows in one pass needs >3 GB)."""
    totals = dict.fromkeys(exprs, 0)
    for offset in range(0, rows, SCAN_CHUNK_ROWS):
        got = (
            lf.slice(offset, SCAN_CHUNK_ROWS)
            .select([e.sum().alias(name) for name, e in exprs.items()])
            .collect(engine="streaming")
        )
        for name in exprs:
            totals[name] += int(got[name][0] or 0)
    return totals


def _length(lf: pl.LazyFrame) -> int:
    return int(lf.select(pl.len()).collect(engine="streaming").item())


def _records(check_id: str, table: str, rows: pl.LazyFrame, value: pl.Expr) -> pl.DataFrame:
    """Provenance for the first affected rows of one check."""
    names = rows.collect_schema().names()
    keys = [c for c in RECORD_KEYS.get(table, ()) if c in names]
    key = (
        pl.concat_str([pl.col(c).cast(pl.String).fill_null("") for c in keys], separator="|")
        if keys
        else pl.lit(None, pl.String)
    )
    return (
        rows.head(RECORDS_PER_CHECK)
        .select(
            pl.lit(check_id).alias("check_id"),
            pl.lit(f"{table}.parquet").alias("source_file"),
            key.alias("source_key"),
            value.cast(pl.String).alias("original_value"),
        )
        .collect(engine="streaming")
    )


class _Run:
    def __init__(self, tables: dict[str, pl.LazyFrame]) -> None:
        self.out = Conformed(tables=dict(tables))
        self.rows: dict[str, int] = {}

    def columns(self, table: str) -> list[str]:
        lf = self.out.tables.get(table)
        return [] if lf is None else lf.collect_schema().names()

    def add(
        self,
        table: str,
        field_: str,
        defect: str,
        disposition: str,
        affected: int,
        total: int,
        *,
        severity: Severity | None = None,
        rows: pl.LazyFrame | None = None,
        value: pl.Expr | None = None,
        note: str = "",
    ) -> None:
        if not affected:
            return
        # De-duplicating identical rows loses nothing, so no limit applies to it.
        limit = None if severity == Severity.INFO else REJECT_LIMITS.get((table, field_))
        check = Check(
            table,
            field_,
            defect,
            disposition,
            affected,
            total,
            severity=severity or (Severity.ERROR if limit is not None else Severity.WARNING),
            reject_limit=limit,
            note=note,
        )
        self.out.checks.append(check)
        if rows is not None:
            expr = value if value is not None else pl.lit(None, pl.String)
            self.out.records.append(_records(check.check_id, table, rows, expr))

    def protect_columns(self) -> None:
        for table, lf in self.out.tables.items():
            names = lf.collect_schema().names()
            clashes = [c for c in names if c in RESERVED_COLUMNS]
            if clashes:
                self.out.tables[table] = lf.rename({c: f"src_{c}" for c in clashes})
            known = KNOWN_COLUMNS.get(table)
            if known is None:
                continue
            for name in names:
                if name not in known:
                    kept_as = f"src_{name}" if name in clashes else name
                    self.out.checks.append(
                        Check(
                            table,
                            name,
                            "unknown_column",
                            "preserved",
                            1,
                            len(names),
                            severity=Severity.INFO,
                            note=f"kept as {kept_as}",
                        )
                    )

    def quarantine(self) -> None:
        """Sets aside rows that can't be identified."""
        services: list[pl.LazyFrame] = []
        for table, lf in list(self.out.tables.items()):
            total = self.rows[table] = _length(lf)
            identifier = IDENTIFIERS.get(table)
            schema = lf.collect_schema()
            removed = 0
            if identifier and identifier in schema:
                reasons: dict[tuple[str, str], pl.Expr] = {
                    (identifier, "missing"): missing(identifier)
                }
                if table in ALL_OR_NOTHING:
                    reasons |= {
                        ("row", "unusable"): pl.any_horizontal(
                            missing(n) | invalid(n, c)
                            for n, c in CONTRACT[table].items()
                            if c.required and is_untyped(schema, n)
                        )
                        & ~missing(identifier)
                    }
                bad = pl.any_horizontal(reasons.values())
                counts = _count(lf, {"__bad": bad}, total)
                removed = counts["__bad"]
                if removed:
                    for (field_, defect), expr in reasons.items():
                        hit = lf.filter(expr)
                        affected = _count(lf, {"n": expr}, total)["n"]
                        if table in ("calendar", "calendar_dates"):
                            continue  # reported per service, below
                        self.add(
                            table,
                            field_,
                            defect,
                            "quarantined",
                            affected,
                            total,
                            rows=hit,
                            value=pl.struct(pl.all()).struct.json_encode(),
                        )
                    self.out.quarantine[table] = (
                        lf.filter(bad).head(QUARANTINE_SAMPLE_ROWS).collect(engine="streaming")
                    )
                    if table in ("calendar", "calendar_dates"):
                        services.append(lf.filter(bad).select("service_id"))
                    self.out.tables[table] = lf.filter(~bad)
            self.out.conservation[table] = {
                "rows_bronze": total,
                "rows_quarantined": removed,
                "rows_deduplicated": 0,
            }
        self._calendar_checks(services)

    def _calendar_checks(self, affected: list[pl.LazyFrame]) -> None:
        if not affected:
            return
        hit = pl.concat(affected).collect(engine="streaming")
        self.out.incomplete_services = (
            hit.lazy().select(clean("service_id").alias("service_id")).drop_nulls().unique()
        ).collect()
        known = [
            self.out.tables[t].select("service_id")
            for t in ("calendar", "calendar_dates")
            if "service_id" in self.columns(t)
        ]
        total = pl.concat(
            [*known, self.out.incomplete_services.lazy()], how="vertical_relaxed"
        ).unique()
        n_services = _length(total)
        for table in ("calendar", "calendar_dates"):
            rows = self.out.quarantine.get(table)
            if rows is None:
                continue
            # Rows with no service_id can't name a service; count each as one.
            ids = rows.select(clean("service_id")).to_series()
            self.add(
                table,
                "row",
                "unusable",
                "quarantined",
                ids.drop_nulls().n_unique() + ids.null_count(),
                n_services,
                rows=rows.lazy(),
                value=pl.struct(pl.all()).struct.json_encode(),
                note="services counted, their calendar is incomplete",
            )

    def primary_keys(self) -> None:
        for table, key in PRIMARY_KEYS.items():
            if key not in self.columns(table):
                continue
            lf = self.out.tables[table]

            def surplus(frame: pl.LazyFrame, column: str) -> int:
                n, unique = (
                    frame.select(pl.len().alias("n"), pl.col(column).n_unique().alias("u"))
                    .collect(engine="streaming")
                    .row(0)
                )
                return n - unique

            if not surplus(lf, key):
                continue
            before = _length(lf)
            lf = lf.unique(maintain_order=True)
            dropped = before - _length(lf)
            self.out.tables[table] = lf
            self.out.conservation[table]["rows_deduplicated"] = dropped
            self.add(
                table, key, "identical_duplicate", "deduplicated", dropped, self.rows[table],
                severity=Severity.INFO,
            )  # fmt: skip
            conflicting = surplus(lf, key)
            self.add(
                table, key, "conflicting_duplicate", "rejected", conflicting, self.rows[table],
                severity=Severity.FATAL,
                rows=lf.filter(pl.col(key).is_duplicated()),
                value=pl.col(key),
            )  # fmt: skip

    def conserve(self) -> None:
        for table, counts in self.out.conservation.items():
            counts["rows_conformed"] = _length(self.out.tables[table])
            accounted = (
                counts["rows_conformed"] + counts["rows_quarantined"] + counts["rows_deduplicated"]
            )
            if accounted != counts["rows_bronze"]:
                raise RuntimeError(f"{table}: rows not conserved: {counts}")

    def attributes(self) -> None:
        """Unusable values of fields that stay in the row."""
        for table, lf in list(self.out.tables.items()):
            schema = lf.collect_schema()
            rows = self.out.conservation[table]["rows_conformed"]
            exprs: dict[tuple[str, str], tuple[pl.Expr, str]] = {}
            spec: dict[str, Column] = CONTRACT.get(table, {})
            for name, col in spec.items():
                if not is_untyped(schema, name) or name == "stop_sequence":
                    continue
                if table in ALL_OR_NOTHING and col.required:
                    continue
                exprs[(name, "invalid")] = (invalid(name, col), name)
                if col.required:
                    exprs[(name, "missing")] = (missing(name), name)
            if table == "stops" and "stop_name" in schema:
                exprs[("stop_name", "missing")] = (missing("stop_name"), "stop_name")
            if not exprs:
                continue
            counts = _count(lf, {f"{f}|{d}": e for (f, d), (e, _) in exprs.items()}, rows)
            for (field_, defect), (expr, source) in exprs.items():
                affected = counts[f"{field_}|{defect}"]
                if affected:
                    self.add(
                        table, field_, defect, "nulled", affected, rows,
                        rows=lf.filter(expr), value=pl.col(source),
                    )  # fmt: skip

        if {"stop_lat", "stop_lon"} <= set(self.columns("stops")):
            stops = self.out.tables["stops"]
            schema = stops.collect_schema()
            if is_untyped(schema, "stop_lat") and is_untyped(schema, "stop_lon"):
                spec = CONTRACT["stops"]
                self.out.tables["stops"] = stops.with_columns(
                    pl.when(missing("stop_lat") | missing("stop_lon"))
                    .then(pl.lit("missing"))
                    .when(
                        invalid("stop_lat", spec["stop_lat"])
                        | invalid("stop_lon", spec["stop_lon"])
                    )
                    .then(pl.lit("invalid"))
                    .otherwise(pl.lit("ok"))
                    .alias("location_state")
                )

    def references(self) -> None:
        for child, column, parents, parent_column, report_blank in REFERENCES:
            if column not in self.columns(child):
                continue
            present = [p for p in parents if parent_column in self.columns(p)]
            if not present:
                if child == "trips" and column == "service_id":
                    self.add(
                        child, "calendar", "absent", "marked", 1, 1, severity=Severity.ERROR,
                        note="neither calendar nor calendar_dates is present",
                    )  # fmt: skip
                continue
            lf = self.out.tables[child]
            rows = self.out.conservation[child]["rows_conformed"]
            ids = (
                pl.concat(
                    [self.out.tables[p].select(clean(parent_column).alias("_ref")) for p in present]
                )
                .drop_nulls()
                .unique()
                .collect(engine="streaming")
                .lazy()
            )
            unresolved = 0
            sample: pl.LazyFrame | None = None
            for offset in range(0, rows, SCAN_CHUNK_ROWS):
                orphans = (
                    lf.slice(offset, SCAN_CHUNK_ROWS)
                    .with_columns(clean(column).alias("_ref"))
                    .filter(pl.col("_ref").is_not_null())
                    .join(ids, on="_ref", how="anti")
                )
                n = _length(orphans)
                unresolved += n
                if n and sample is None:
                    sample = orphans.head(RECORDS_PER_CHECK).collect(engine="streaming").lazy()
            self.add(
                child, column, "unresolved", "marked", unresolved, rows,
                rows=sample, value=pl.col(column),
            )  # fmt: skip
            if report_blank:
                blank = _count(lf, {"n": missing(column)}, rows)["n"]
                if blank:
                    self.add(
                        child, column, "missing", "marked", blank, rows,
                        rows=lf.filter(missing(column)), value=pl.col(column),
                    )  # fmt: skip

    def sequences(self) -> None:
        columns = set(self.columns("stop_times"))
        if not {"trip_id", "stop_id", "stop_sequence"} <= columns:
            return
        lf = self.out.tables["stop_times"]
        parsed = (
            clean("stop_sequence").cast(pl.Int32, strict=False)
            if is_untyped(lf.collect_schema(), "stop_sequence")
            else pl.col("stop_sequence").cast(pl.Int32, strict=False)
        )
        rows = lf.select("trip_id", "stop_id", parsed.alias("stop_sequence"))
        trips = 0
        parts: list[pl.DataFrame] = []
        for bucket in range(SEQUENCE_BUCKETS):
            chunk = rows.filter(pl.col("trip_id").hash() % SEQUENCE_BUCKETS == bucket).collect(
                engine="streaming"
            )
            trips += chunk["trip_id"].n_unique()
            parts.append(broken_trips(chunk))
        self.out.broken_trips = pl.concat(parts).sort("trip_id")
        self.add(
            "stop_times", "stop_sequence", "broken_trip", "isolated",
            self.out.broken_trips.height, trips,
            rows=self.out.broken_trips.lazy(), value=pl.col("trip_id"),
            note="trips counted, they contribute no edges",
        )  # fmt: skip


def apply_limits(checks: Iterable[Check]) -> list[Check]:
    """Marks `fatal` every check whose (table, field) is over its limit. Defects
    of one field (blank plus unresolved, say) count together."""
    checks = list(checks)
    affected: dict[tuple[str, str], int] = {}
    for c in checks:
        if c.reject_limit is not None:
            affected[(c.table, c.field)] = affected.get((c.table, c.field), 0) + c.affected
    out = []
    for c in checks:
        over = (
            c.reject_limit is not None
            and c.total > 0
            and affected[(c.table, c.field)] / c.total > c.reject_limit
        )
        out.append(replace(c, severity=Severity.FATAL) if over else c)
    return out


def conform(tables: dict[str, pl.LazyFrame]) -> Conformed:
    """Applies the reliability model to a structurally valid snapshot."""
    run = _Run(tables)
    run.protect_columns()
    run.quarantine()
    run.primary_keys()
    run.conserve()
    run.attributes()
    run.references()
    run.sequences()
    run.out.checks = apply_limits(run.out.checks)
    return run.out


_STATES = pl.Enum(["resolved", "missing", "unresolved"])
_ARTIFACT_REFERENCES: tuple[tuple[tuple[str, ...], str, tuple[str, ...], str], ...] = (
    (
        ("stop_times", "internal_stop_times", "crossing_stop_times"),
        "trip_id",
        ("trips",),
        "trip_id",
    ),
    (
        ("stop_times", "internal_stop_times", "crossing_stop_times"),
        "stop_id",
        ("stops",),
        "stop_id",
    ),
    (("trips", "internal_trips", "crossing_trips"), "route_id", ("routes",), "route_id"),
    (
        ("trips", "internal_trips", "crossing_trips"),
        "service_id",
        ("calendar", "calendar_dates"),
        "service_id",
    ),
    (
        ("routes", "internal_routes", "crossing_routes", "mixed_routes"),
        "agency_id",
        ("agency",),
        "agency_id",
    ),
    (("stops", "internal_stops"), "parent_station", ("stops",), "stop_id"),
)


def _state(df: pl.DataFrame, column: str, parent_ids: pl.DataFrame) -> pl.Expr:
    """`resolved` / `missing` / `unresolved` for one reference column. Works from
    the column's distinct values, so the (large) frame is never joined or copied."""
    values = df.select(pl.col(column).unique()).with_columns(clean(column).alias("_ref"))
    blank = values.filter(pl.col("_ref").is_null())[column].implode()
    orphans = (
        values.filter(pl.col("_ref").is_not_null())
        .join(parent_ids, on="_ref", how="anti")[column]
        .implode()
    )
    return (
        pl.when(pl.col(column).is_null() | pl.col(column).is_in(blank))
        .then(pl.lit("missing"))
        .when(pl.col(column).is_in(orphans))
        .then(pl.lit("unresolved"))
        .otherwise(pl.lit("resolved"))
        .cast(_STATES)
    )


def mark_relationships(
    artifacts: dict[str, pl.DataFrame], conformed: Conformed
) -> dict[str, pl.DataFrame]:
    """Adds `<column>_state` beside every reference in the Silver artifacts, and
    `sequence_state` / `calendar_state` to trips."""
    out = dict(artifacts)
    for names, column, parents, parent_column in _ARTIFACT_REFERENCES:
        frames = [
            conformed.tables[p].select(clean(parent_column).alias("_ref"))
            for p in parents
            if p in conformed.tables
            and parent_column in conformed.tables[p].collect_schema().names()
        ]
        ids = (
            pl.concat(frames).drop_nulls().unique().collect(engine="streaming")
            if frames
            else pl.DataFrame(schema={"_ref": pl.String})
        )
        for name in names:
            df = out.get(name)
            if df is None or column not in df.columns:
                continue
            out[name] = df.with_columns(_state(df, column, ids).alias(f"{column}_state"))

    broken = conformed.broken_trips["trip_id"].implode()
    incomplete = conformed.incomplete_services["service_id"].implode()
    for name in ("trips", "internal_trips", "crossing_trips"):
        df = out.get(name)
        if df is None:
            continue
        states = [
            pl.when(pl.col("trip_id").is_in(broken))
            .then(pl.lit("broken"))
            .otherwise(pl.lit("ok"))
            .alias("sequence_state")
        ]
        if "service_id" in df.columns:
            states.append(
                pl.when(pl.col("service_id").is_in(incomplete))
                .then(pl.lit("incomplete"))
                .otherwise(pl.lit("complete"))
                .alias("calendar_state")
            )
        out[name] = df.with_columns(states)
    return out
