"""Edge geometry: a drawable line for every edge of the station graph (ADR 0017).

Every edge gets the straight line between its two station positions, unless a
`GeometrySource` supplies a better one. That is the seam for road- or
rail-following geometry: a source may cover only some edges, and whatever it
leaves out, or gets wrong, stays a straight line. Consumers read the same
columns either way.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Protocol

import polars as pl

STRAIGHT_LINE = "straight_line"
_EARTH_RADIUS_M = 6_371_008.8
# About a centimetre: a source's line must end on the station, not merely near it.
_END_TOLERANCE_DEG = 1e-7

SCHEMA: dict[str, pl.DataType] = {
    "edge_key": pl.Int64(),
    "geometry_source": pl.String(),
    "coordinates": pl.List(pl.List(pl.Float64())),
    "length_m": pl.Float64(),
}

Point = tuple[float, float]  # (lon, lat)


class GeometrySource(Protocol):
    name: str

    def shapes(self, edges: pl.DataFrame) -> pl.DataFrame:
        """`(edge_key, coordinates)` for the edges this source can draw. `edges`
        has `edge_key, mode, source_station_id, target_station_id, source_lon,
        source_lat, target_lon, target_lat`."""
        ...


def haversine_m(lat1: pl.Expr, lon1: pl.Expr, lat2: pl.Expr, lon2: pl.Expr) -> pl.Expr:
    rad = math.pi / 180.0
    dphi = (lat2 - lat1) * rad
    dlam = (lon2 - lon1) * rad
    a = (dphi / 2).sin() ** 2 + (lat1 * rad).cos() * (lat2 * rad).cos() * (dlam / 2).sin() ** 2
    return 2 * _EARTH_RADIUS_M * a.sqrt().arcsin()


def _length_m(line: list[Point]) -> float:
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(line, line[1:], strict=False):
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        a = (
            math.sin((phi2 - phi1) / 2) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
        )
        total += 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))
    return total


def _valid_line(line: object, start: Point, end: Point) -> list[Point] | None:
    """The line as points, or None if it breaks the ADR 0017 rules."""
    if not isinstance(line, list) or len(line) < 2:
        return None
    points: list[Point] = []
    for point in line:
        if point is None or len(point) != 2 or any(v is None for v in point):
            return None
        lon, lat = point
        # Also false for NaN.
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return None
        points.append((lon, lat))
    for actual, expected in ((points[0], start), (points[-1], end)):
        if any(abs(a - e) > _END_TOLERANCE_DEG for a, e in zip(actual, expected, strict=True)):
            return None
    return points


def build_edge_geometry(
    nodes: pl.DataFrame, edges: pl.DataFrame, source: GeometrySource | None = None
) -> tuple[pl.DataFrame, dict[str, int]]:
    """One row per edge, in `edges` order, and the counts of what could not be
    drawn or was refused from `source`."""
    positions = nodes.select("station_id", "station_lon", "station_lat")
    located = edges.select("edge_key", "mode", "source_station_id", "target_station_id")
    for end in ("source", "target"):
        located = located.join(
            positions.rename(
                {
                    "station_id": f"{end}_station_id",
                    "station_lon": f"{end}_lon",
                    "station_lat": f"{end}_lat",
                }
            ),
            on=f"{end}_station_id",
            how="left",
            maintain_order="left",
        )

    shapes: dict[int, object] = {}
    rejected = 0
    if source is not None:
        supplied = source.shapes(located)
        times = Counter(supplied["edge_key"])
        for key, line in supplied.select("edge_key", "coordinates").iter_rows():
            if times[key] == 1:
                shapes[key] = line
        # Ambiguous edges, counted once each.
        rejected += sum(1 for n in times.values() if n > 1)

    rows: list[dict[str, object]] = []
    undrawable = 0
    for edge in located.iter_rows(named=True):
        key = edge["edge_key"]
        ends = (edge["source_lon"], edge["source_lat"], edge["target_lon"], edge["target_lat"])
        row: dict[str, object] = {"edge_key": key}
        supplied_line = shapes.pop(key, None)
        if any(v is None for v in ends):
            undrawable += 1
            rejected += supplied_line is not None
        else:
            start, stop = (ends[0], ends[1]), (ends[2], ends[3])
            line, name = [start, stop], STRAIGHT_LINE
            if supplied_line is not None and source is not None:
                better = _valid_line(supplied_line, start, stop)
                if better is None:
                    rejected += 1
                else:
                    line, name = better, source.name
            row |= {"geometry_source": name, "coordinates": line, "length_m": _length_m(line)}
        rows.append(row)
    # Lines for edges that don't exist.
    rejected += len(shapes)

    geometry = pl.DataFrame(rows, schema=SCHEMA)
    return geometry, {"edges_without_geometry": undrawable, "rejected_edge_shapes": rejected}
