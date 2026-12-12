"""GTFS `route_type` -> a small mode family (ADR 0015).

The Swiss feed uses the *extended* route types (100-1700) rather than the basic
0-7. Map both to one family so edges, filters and the map all speak the same
small vocabulary. Anything unrecognised is `other` — never an error, so a new
route type in a future feed degrades to a grey line instead of failing a run.
"""

from __future__ import annotations

import polars as pl

MODES = ("rail", "metro", "tram", "bus", "ferry", "cable", "funicular", "other")


def mode_family(route_type: pl.Expr) -> pl.Expr:
    t = route_type.cast(pl.Int32, strict=False)
    return (
        pl.when(t.is_null())
        .then(pl.lit("other"))
        .when(t.is_in([2, 12]) | t.is_between(100, 199))
        .then(pl.lit("rail"))
        .when(t.is_in([1]) | t.is_between(400, 499))
        .then(pl.lit("metro"))
        .when(t.is_in([0]) | t.is_between(900, 999))
        .then(pl.lit("tram"))
        .when(t.is_in([3, 11]) | t.is_between(200, 299) | t.is_between(700, 899))
        .then(pl.lit("bus"))
        .when(t.is_in([4]) | t.is_between(1000, 1099) | t.is_between(1200, 1299))
        .then(pl.lit("ferry"))
        .when(t.is_in([5, 6]) | t.is_between(1300, 1399))
        .then(pl.lit("cable"))
        .when(t.is_in([7]) | t.is_between(1400, 1499))
        .then(pl.lit("funicular"))
        .otherwise(pl.lit("other"))
    )
