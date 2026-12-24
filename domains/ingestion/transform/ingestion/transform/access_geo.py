"""Where points lie: in Switzerland, and in which canton (Sprint 08).

`city.Polygon.contains` is built for a city's few hundred stations and tests one position at a
time. Reachability tests about 130,000 positions (stations, places and hexagon sample points), so
this tests all of them against one ring edge at a time, with Polars doing the arithmetic.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .city import Polygon, read_geojson

BOUNDARIES = Path(__file__).resolve().parents[2] / "boundaries"


@dataclass(frozen=True)
class Canton:
    ak: str
    name: str
    polygon: Polygon


def inside(lat: pl.Series, lon: pl.Series, polygon: Polygon) -> pl.Series:
    """Whether each position is in the polygon (odd number of its rings: a hole is outside)."""
    n = len(lat)
    box = polygon.box
    frame = pl.DataFrame({"i": pl.int_range(n, eager=True), "lat": lat, "lon": lon}).filter(
        pl.col("lat").is_between(box.min_lat, box.max_lat)
        & pl.col("lon").is_between(box.min_lon, box.max_lon)
    )
    found = pl.Series("in", [False] * n)
    if frame.is_empty():
        return found
    ys, xs = frame["lat"], frame["lon"]
    hit = pl.Series([False] * frame.height)
    for rings in polygon.polygons:
        parity = pl.Series([False] * frame.height)
        for ring in rings:
            x1, y1 = ring[-1]
            for x2, y2 in ring:
                if y1 != y2:
                    crosses = ((ys < y1) != (ys < y2)) & (
                        xs < (x2 - x1) * (ys - y1) / (y2 - y1) + x1
                    )
                    parity = parity ^ crosses
                x1, y1 = x2, y2
        hit = hit | parity
    return found.scatter(frame["i"], hit)


def country() -> Polygon:
    return read_geojson(BOUNDARIES / "country-ch.geojson", "country-ch.geojson")


def cantons() -> list[Canton]:
    out = []
    for path in sorted(BOUNDARIES.glob("canton-*.geojson")):
        properties = json.loads(path.read_text())["properties"]
        out.append(Canton(properties["ak"], properties["name"], read_geojson(path, path.name)))
    return out


@dataclass(frozen=True)
class Municipality:
    bfs: int
    name: str
    canton: str
    polygon: Polygon


def municipalities(path: Path | None = None) -> list[Municipality]:
    """Every current municipality of `municipalities-ch.geojson`, simplified to about 200 m."""
    path = path or BOUNDARIES / "municipalities-ch.geojson"
    out = []
    for feature in json.loads(path.read_text())["features"]:
        geometry = feature["geometry"]
        polygons = (
            geometry["coordinates"]
            if geometry["type"] == "MultiPolygon"
            else [geometry["coordinates"]]
        )
        properties = feature["properties"]
        polygon = Polygon(
            str(properties["bfs"]),
            tuple(
                tuple([(float(x), float(y)) for x, y in ring] for ring in rings)
                for rings in polygons
            ),
        )
        out.append(
            Municipality(int(properties["bfs"]), properties["name"], properties["canton"], polygon)
        )
    return out


def locate_municipality(
    lat: pl.Series, lon: pl.Series, in_switzerland: pl.Series, path: Path | None = None
) -> pl.Series:
    """The BFS number of the municipality of each position, null outside Switzerland.

    Municipalities are simplified to about 200 m, so a position in Switzerland can be in none (a
    pier, or a position on a boundary); it is given the municipality with the nearest vertex."""
    found: list[int | None] = [None] * len(lat)
    places = municipalities(path)
    for municipality in places:
        for i in inside(lat, lon, municipality.polygon).arg_true().to_list():
            if found[i] is None:
                found[i] = municipality.bfs
    missing = [i for i, bfs in enumerate(found) if bfs is None and in_switzerland[i]]
    if missing:
        vertices = pl.DataFrame(
            [
                (m.bfs, x, y)
                for m in places
                for polygon in m.polygon.polygons
                for ring in polygon
                for x, y in ring
            ],
            schema={"bfs": pl.Int32, "x": pl.Float64, "y": pl.Float64},
            orient="row",
        )
        for i in missing:
            distance = (vertices["x"] - lon[i]) ** 2 + (vertices["y"] - lat[i]) ** 2
            found[i] = int(vertices["bfs"][distance.arg_min()])
    return pl.Series("municipality", found, dtype=pl.Int32)


def locate(lat: pl.Series, lon: pl.Series) -> tuple[pl.Series, pl.Series]:
    """`(canton, in_switzerland)` for each position.

    A position is in Switzerland if it is in the country polygon or in a canton's. Cantons are
    simplified to about 200 m and the country to about 500 m, so a position can be in the country
    and in no canton; it is given the canton with the nearest vertex. Outside Switzerland the
    canton is null."""
    found: list[str | None] = [None] * len(lat)
    for canton in cantons():
        for i in inside(lat, lon, canton.polygon).arg_true().to_list():
            if found[i] is None:
                found[i] = canton.ak
    in_country = inside(lat, lon, country())
    in_ch = pl.Series("in_switzerland", [f is not None for f in found]) | in_country
    missing = [i for i, ak in enumerate(found) if ak is None and in_country[i]]
    if missing:
        vertices = [
            (canton.ak, x, y)
            for canton in cantons()
            for polygon in canton.polygon.polygons
            for ring in polygon
            for x, y in ring
        ]
        for i in missing:
            x0, y0 = lon[i], lat[i]
            found[i] = min(vertices, key=lambda v: (v[1] - x0) ** 2 + (v[2] - y0) ** 2)[0]
    return pl.Series("canton", found, dtype=pl.String), in_ch.alias("in_switzerland")
