"""The Silver typed data contract (ADR 0015).

Bronze is raw: every GTFS column is a string. Silver is typed, and every
downstream consumer (graph, map, scheduled-vehicle animation, the GTFS-RT
join) relies on these types, so the casts live in exactly one place — here.

Principles (ADR 0016):

* **Casting only.** This module types values and never removes a row. Which rows
  are kept, marked or quarantined is decided once, in `reliability.py`, using the
  predicates defined here, so what is counted and what is acted on cannot differ.
* **A value that cannot be used becomes null**: unparseable, or outside the range
  its column allows.
* **Unknown columns and tables pass through untouched.**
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

CONTRACT_VERSION = "4"
# Bump whenever the same input can produce different output.
TRANSFORM_VERSION = "4.0.0"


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
    # True: a blank value is a defect too, not just an unparseable one.
    required: bool = False
    # Silver name when it differs from the GTFS name (times become *_secs so a
    # consumer can't mistake seconds for a clock time).
    rename: str | None = None
    # Value substituted for null (GTFS-defined defaults).
    default: int | None = None
    # Inclusive range of meaningful values; anything outside is unusable.
    bounds: tuple[float, float] | None = None


CONTRACT: dict[str, dict[str, Column]] = {
    "stops": {
        "stop_lat": Column(Kind.FLOAT64, required=True, bounds=(-90, 90)),
        "stop_lon": Column(Kind.FLOAT64, required=True, bounds=(-180, 180)),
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
        "exception_type": Column(Kind.INT8, required=True, bounds=(1, 2)),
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


def clean(name: str) -> pl.Expr:
    """Trimmed string, with blank -> null (GTFS blank means 'not given')."""
    s = pl.col(name).cast(pl.String).str.strip_chars()
    return pl.when(s == "").then(None).otherwise(s)


def _parsed(name: str, col: Column) -> pl.Expr:
    s = clean(name)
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


def _usable(name: str, col: Column) -> pl.Expr:
    """The typed value, or null when the text can't be used."""
    value = _parsed(name, col)
    if col.bounds is None:
        return value
    return pl.when(value.is_between(*col.bounds)).then(value).otherwise(None)


def is_untyped(schema: pl.Schema, name: str) -> bool:
    return name in schema and schema[name] == pl.String


def missing(name: str) -> pl.Expr:
    """True where no value was given."""
    return clean(name).is_null()


def invalid(name: str, col: Column) -> pl.Expr:
    """True where a value was given but can't be used."""
    return clean(name).is_not_null() & _usable(name, col).is_null()


def typed(table: str, lf: pl.LazyFrame) -> pl.LazyFrame:
    """Applies the contract to one table. No row is removed; unusable values
    become null."""
    spec = CONTRACT.get(table)
    if not spec:
        return lf
    schema = lf.collect_schema()

    casts: list[pl.Expr] = []
    drops: list[str] = []
    for name, col in spec.items():
        if not is_untyped(schema, name):
            continue
        out = _usable(name, col)
        if col.default is not None:
            out = out.fill_null(col.default)
        casts.append(out.alias(col.rename or name))
        if col.rename:
            drops.append(name)

    if casts:
        lf = lf.with_columns(casts)
    return lf.drop(drops) if drops else lf


def apply_contract(tables: Tables) -> dict[str, pl.LazyFrame]:
    """Types every table (lazily). Idempotent; unknown tables pass through."""
    return {name: typed(name, lf) for name, lf in as_lazy(tables).items()}
