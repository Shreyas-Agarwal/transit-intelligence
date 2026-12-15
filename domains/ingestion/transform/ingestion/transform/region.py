"""The Zurich box, kept only until the city view replaces it (Sprint 07, Objective 4).

Silver has no region (contract 4). The web export and the delay sweeps still describe Zurich, so
they apply this box themselves, on read. `cities.toml` and the view function take its place.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl


@dataclass(frozen=True)
class ZurichConfig:
    """A lat/lon bounding box (WGS84) around the City of Zürich, the airport (Kloten) and the
    inner agglomeration."""

    min_lat: float = 47.32
    max_lat: float = 47.46
    min_lon: float = 8.44
    max_lon: float = 8.63


def inside(lat: str, lon: str, box: ZurichConfig | None = None) -> pl.Expr:
    """True where the position given by columns `lat` and `lon` is inside the box."""
    c = box or ZurichConfig()
    return (
        pl.col(lat).is_between(c.min_lat, c.max_lat) & pl.col(lon).is_between(c.min_lon, c.max_lon)
    ).fill_null(False)
