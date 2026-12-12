"""Shared table types.

The real nationwide feed is large (tens of millions of `stop_times` rows, all
string columns), so the pipeline passes tables around as `LazyFrame`s over
Bronze Parquet and lets Polars stream them. Every stage still accepts eager
`DataFrame`s too (tests build small ones by hand) and normalises through
`as_lazy`.
"""

from __future__ import annotations

from collections.abc import Mapping

import polars as pl

TableLike = pl.DataFrame | pl.LazyFrame
Tables = Mapping[str, TableLike]


def as_lazy(tables: Tables) -> dict[str, pl.LazyFrame]:
    return {name: t.lazy() for name, t in tables.items()}
