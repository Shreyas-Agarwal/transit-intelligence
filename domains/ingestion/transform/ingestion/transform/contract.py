"""The Silver typed data contract (ADR 0015).

Bronze is raw: every GTFS column is a string. Silver is typed, and every
downstream consumer (graph, map, scheduled-vehicle animation, the GTFS-RT
join) relies on these types, so the casts live in exactly one place — here.

Principles:

* **Strict on structure, tolerant on content.** A missing required column or a
  broken key relationship rejects the snapshot (see `validate.py`). A single
  malformed *value* does not: a row whose *required* typed value cannot be
  parsed is **quarantined** (excluded from Silver, counted, and kept for
  inspection), and an unparseable *optional* value becomes null and is counted.
  Nothing is ever dropped or nulled silently, and a table with more than
  `MAX_QUARANTINE_RATIO` bad rows rejects the snapshot.
* **Unknown columns and tables pass through untouched** — this feed already has
  columns the GTFS spec doesn't define (`original_stop_id`, `hints`, ...).
* **Idempotent.** Casting already-typed data is a no-op, so every stage may call
  `apply_contract` defensively.
* **GTFS times are seconds, not clock times.** `HH:MM:SS` may exceed 24:00:00
  (a trip that runs past midnight is still part of the previous service day), so
  they are stored as Int32 seconds since the service day's start — never parsed
  as a time of day.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import polars as pl

from .tables import Tables, as_lazy

CONTRACT_VERSION = "2"

# A table with a larger share of quarantined rows than this is rejected as a
# whole: that is a broken feed, not a few bad rows.
MAX_QUARANTINE_RATIO = 0.001


class Kind(StrEnum):
    INT8 = "int8"
    INT16 = "int16"
    INT32 = "int32"
    FLOAT64 = "float64"
    BOOL = "bool"
    DATE = "date"  # GTFS YYYYMMDD
    SECONDS = "seconds"  # GTFS HH:MM:SS (hours may exceed 24) -> Int32 seconds


@dataclass(frozen=True)
class Column:
    kind: Kind
    # True: an unparseable value makes the row unusable -> quarantine it.
    # False: an unparseable value becomes null and is only counted.
    required: bool = False
    # Silver name when it differs from the GTFS name (times become *_secs so a
    # consumer can't mistake seconds for a clock time).
    rename: str | None = None
    # Value substituted for null (GTFS-defined defaults).
    default: int | None = None


CONTRACT: dict[str, dict[str, Column]] = {
    "stops": {
        "stop_lat": Column(Kind.FLOAT64, required=True),
        "stop_lon": Column(Kind.FLOAT64, required=True),
        "location_type": Column(Kind.INT8, default=0),
    },
    "routes": {"route_type": Column(Kind.INT16)},
    "trips": {"direction_id": Column(Kind.INT8)},
    "stop_times": {
        "stop_sequence": Column(Kind.INT32, required=True),
        "arrival_time": Column(Kind.SECONDS, rename="arrival_secs"),
        "departure_time": Column(Kind.SECONDS, rename="departure_secs"),
        "pickup_type": Column(Kind.INT8, default=0),
        "drop_off_type": Column(Kind.INT8, default=0),
    },
    "calendar": {
        "monday": Column(Kind.BOOL, required=True),
        "tuesday": Column(Kind.BOOL, required=True),
        "wednesday": Column(Kind.BOOL, required=True),
        "thursday": Column(Kind.BOOL, required=True),
        "friday": Column(Kind.BOOL, required=True),
        "saturday": Column(Kind.BOOL, required=True),
        "sunday": Column(Kind.BOOL, required=True),
        "start_date": Column(Kind.DATE, required=True),
        "end_date": Column(Kind.DATE, required=True),
    },
    "calendar_dates": {
        "date": Column(Kind.DATE, required=True),
        "exception_type": Column(Kind.INT8, required=True),
    },
    "frequencies": {
        "start_time": Column(Kind.SECONDS, required=True, rename="start_secs"),
        "end_time": Column(Kind.SECONDS, required=True, rename="end_secs"),
        "headway_secs": Column(Kind.INT32, required=True),
        "exact_times": Column(Kind.INT8, default=0),
    },
    "transfers": {
        "transfer_type": Column(Kind.INT8),
        "min_transfer_time": Column(Kind.INT32),
    },
    "feed_info": {
        "feed_start_date": Column(Kind.DATE),
        "feed_end_date": Column(Kind.DATE),
    },
}

_DTYPES: dict[Kind, pl.DataType] = {
    Kind.INT8: pl.Int8(),
    Kind.INT16: pl.Int16(),
    Kind.INT32: pl.Int32(),
    Kind.FLOAT64: pl.Float64(),
    Kind.BOOL: pl.Boolean(),
    Kind.DATE: pl.Date(),
    Kind.SECONDS: pl.Int32(),
}

_TIME_PATTERN = r"^(\d+):([0-5]\d):([0-5]\d)$"


def _clean(name: str) -> pl.Expr:
    """Trimmed string, with blank -> null (GTFS blank means 'not given')."""
    s = pl.col(name).cast(pl.String).str.strip_chars()
    return pl.when(s == "").then(None).otherwise(s)


def _parsed(name: str, col: Column) -> pl.Expr:
    s = _clean(name)
    match col.kind:
        case Kind.FLOAT64:
            return s.cast(pl.Float64, strict=False)
        case Kind.INT8 | Kind.INT16 | Kind.INT32:
            return s.cast(_DTYPES[col.kind], strict=False)
        case Kind.BOOL:
            flag = s.cast(pl.Int8, strict=False)
            return pl.when(flag == 1).then(True).when(flag == 0).then(False).otherwise(None)
        case Kind.DATE:
            return s.str.to_date("%Y%m%d", strict=False)
        case Kind.SECONDS:
            g = s.str.extract_groups(_TIME_PATTERN)
            return (
                g.struct.field("1").cast(pl.Int64, strict=False) * 3600
                + g.struct.field("2").cast(pl.Int64, strict=False) * 60
                + g.struct.field("3").cast(pl.Int64, strict=False)
            ).cast(pl.Int32, strict=False)


def _is_untyped(schema: pl.Schema, name: str) -> bool:
    return name in schema and schema[name] == pl.String


def _bad(name: str, col: Column) -> pl.Expr:
    """True where a value was given but could not be parsed."""
    return _clean(name).is_not_null() & _parsed(name, col).is_null()


def typed(table: str, lf: pl.LazyFrame, *, drop_invalid: bool = True) -> pl.LazyFrame:
    """Applies the contract to one table. Rows whose *required* typed values
    are unparseable are excluded when `drop_invalid` (they are surfaced by
    `quarantined`); optional unparseable values become null."""
    spec = CONTRACT.get(table)
    if not spec:
        return lf
    schema = lf.collect_schema()

    invalid: list[pl.Expr] = []
    casts: list[pl.Expr] = []
    drops: list[str] = []
    for name, col in spec.items():
        if not _is_untyped(schema, name):
            continue
        if col.required:
            invalid.append(_bad(name, col))
        out = _parsed(name, col)
        if col.default is not None:
            out = out.fill_null(col.default)
        casts.append(out.alias(col.rename or name))
        if col.rename:
            drops.append(name)

    if drop_invalid and invalid:
        lf = lf.filter(~pl.any_horizontal(invalid))
    if casts:
        lf = lf.with_columns(casts)
    return lf.drop(drops) if drops else lf


def apply_contract(tables: Tables, *, drop_invalid: bool = True) -> dict[str, pl.LazyFrame]:
    """Types every table (lazily). Idempotent; unknown tables pass through."""
    return {
        name: typed(name, lf, drop_invalid=drop_invalid) for name, lf in as_lazy(tables).items()
    }


@dataclass
class ParseReport:
    rows: int
    # Rows excluded from Silver: a required typed value was unparseable.
    quarantined_rows: int
    # Optional columns -> count of given-but-unparseable values (set to null).
    nulled_values: dict[str, int]


ANALYZE_CHUNK_ROWS = 5_000_000


def analyze(table: str, lf: pl.LazyFrame) -> ParseReport | None:
    """Counts what `typed` will quarantine / null, in streaming chunks of
    `ANALYZE_CHUNK_ROWS` (parsing all ~50M `stop_times` rows in one pass needs
    >3 GB). `None` when the table has no untyped contract columns."""
    spec = CONTRACT.get(table)
    if not spec:
        return None
    schema = lf.collect_schema()
    present = {n: c for n, c in spec.items() if _is_untyped(schema, n)}
    if not present:
        return None

    required = [_bad(n, c) for n, c in present.items() if c.required]
    optional = {n: _bad(n, c) for n, c in present.items() if not c.required}
    exprs = [pl.len().alias("__rows")]
    if required:
        exprs.append(pl.any_horizontal(required).sum().alias("__quarantined"))
    exprs += [e.sum().alias(n) for n, e in optional.items()]

    rows = quarantined_rows = 0
    nulled = dict.fromkeys(optional, 0)
    offset = 0
    while True:
        chunk = lf.slice(offset, ANALYZE_CHUNK_ROWS).select(exprs).collect(engine="streaming")
        n = int(chunk["__rows"][0])
        rows += n
        if required:
            quarantined_rows += int(chunk["__quarantined"][0])
        for name in optional:
            nulled[name] += int(chunk[name][0] or 0)
        if n < ANALYZE_CHUNK_ROWS:
            break
        offset += ANALYZE_CHUNK_ROWS

    return ParseReport(
        rows=rows,
        quarantined_rows=quarantined_rows,
        nulled_values={n: c for n, c in nulled.items() if c},
    )


def quarantined(table: str, lf: pl.LazyFrame, limit: int = 10_000) -> pl.DataFrame:
    """The raw rows `typed` excludes (first `limit`), for inspection."""
    spec = CONTRACT.get(table)
    schema = lf.collect_schema()
    required = [
        _bad(n, c) for n, c in (spec or {}).items() if c.required and _is_untyped(schema, n)
    ]
    if not required:
        return lf.head(0).collect()
    return lf.filter(pl.any_horizontal(required)).head(limit).collect(engine="streaming")
