"""The list of cities (`cities.toml`) and what a city is: an id, a name, a source and a boundary.

A city is a view over the national network (`city_view.py`), so nothing here touches Silver.
A boundary is a bounding box, the area of a GeoJSON file (swisstopo municipality polygons, in
`boundaries/`), or a union of those.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import polars as pl

CITIES_FILE = Path(__file__).resolve().parents[2] / "cities.toml"
BOUNDARIES_DIR = CITIES_FILE.parent / "boundaries"
_ID = re.compile(r"[a-z0-9][a-z0-9-]*")


class CityError(ValueError):
    """`cities.toml` is malformed, or a city is unknown."""


class Boundary(Protocol):
    """Where a city is: says which positions are inside."""

    def contains(self, lat: str, lon: str) -> pl.Expr:
        """True where the position in columns `lat` and `lon` is inside."""
        ...

    def bounds(self) -> BoundingBox:
        """The smallest box around it, for placing a map."""
        ...

    def describe(self) -> dict[str, object]:
        """What the boundary is made of, written into each cached view."""
        ...


@dataclass(frozen=True)
class BoundingBox:
    """A latitude/longitude box (WGS84)."""

    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    def __post_init__(self) -> None:
        if not (-90 <= self.min_lat < self.max_lat <= 90):
            raise CityError(f"latitudes {self.min_lat}..{self.max_lat} are not a range in -90..90")
        if not (-180 <= self.min_lon < self.max_lon <= 180):
            raise CityError(f"longitudes {self.min_lon}..{self.max_lon} are not a range")

    def contains(self, lat: str, lon: str) -> pl.Expr:
        return (
            pl.col(lat).is_between(self.min_lat, self.max_lat)
            & pl.col(lon).is_between(self.min_lon, self.max_lon)
        ).fill_null(False)

    def bounds(self) -> BoundingBox:
        return self

    def describe(self) -> dict[str, object]:
        return {"type": "bbox", **asdict(self)}


Ring = list[tuple[float, float]]  # (lon, lat) points, as GeoJSON has them


def _in_ring(lon: float, lat: float, ring: Ring) -> bool:
    """Ray casting: whether a horizontal ray from the point crosses the ring an odd number of
    times."""
    inside = False
    x1, y1 = ring[-1]
    for x2, y2 in ring:
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
        x1, y1 = x2, y2
    return inside


@dataclass(frozen=True)
class Polygon:
    """The area of a GeoJSON file (WGS84): the polygons of a Feature, with their holes.

    A position is inside when it is in an odd number of a polygon's rings, so a hole is outside.
    A box around the polygon rules out most positions before any ray is cast."""

    file: str
    polygons: tuple[tuple[Ring, ...], ...]

    @property
    def box(self) -> BoundingBox:
        points = [p for polygon in self.polygons for ring in polygon for p in ring]
        lons, lats = [p[0] for p in points], [p[1] for p in points]
        return BoundingBox(min(lats), max(lats), min(lons), max(lons))

    def contains(self, lat: str, lon: str) -> pl.Expr:
        box = self.box
        candidate = box.contains(lat, lon)

        def test(columns: pl.Series) -> pl.Series:
            fields = columns.struct.unnest()
            return pl.Series(
                [
                    bool(c)
                    and any(
                        sum(_in_ring(x, y, ring) for ring in polygon) % 2 == 1
                        for polygon in self.polygons
                    )
                    for c, y, x in zip(fields["candidate"], fields[lat], fields[lon], strict=True)
                ],
                dtype=pl.Boolean,
            )

        return (
            pl.struct(candidate.alias("candidate"), pl.col(lat), pl.col(lon))
            .map_batches(test, return_dtype=pl.Boolean)
            .fill_null(False)
        )

    def bounds(self) -> BoundingBox:
        return self.box

    def describe(self) -> dict[str, object]:
        digest = hashlib.sha256(repr(self.polygons).encode()).hexdigest()
        return {"type": "geojson", "file": self.file, "sha256": digest}


@dataclass(frozen=True)
class Union:
    """Inside any of its parts."""

    parts: tuple[Boundary, ...]

    def contains(self, lat: str, lon: str) -> pl.Expr:
        return pl.any_horizontal(*(part.contains(lat, lon) for part in self.parts))

    def bounds(self) -> BoundingBox:
        boxes = [part.bounds() for part in self.parts]
        return BoundingBox(
            min(b.min_lat for b in boxes),
            max(b.max_lat for b in boxes),
            min(b.min_lon for b in boxes),
            max(b.max_lon for b in boxes),
        )

    def describe(self) -> dict[str, object]:
        return {"type": "union", "parts": [part.describe() for part in self.parts]}


@dataclass(frozen=True)
class City:
    id: str
    name: str
    country: str
    source: str
    boundary: Boundary


def read_geojson(path: Path, name: str) -> Polygon:
    """The polygons of a GeoJSON Feature file, relative to `boundaries/`."""
    try:
        geometry = json.loads(path.read_text())["geometry"]
    except (OSError, ValueError, KeyError) as error:
        raise CityError(f"boundary file {name!r} cannot be read: {error}") from None
    if geometry.get("type") == "Polygon":
        polygons = [geometry["coordinates"]]
    elif geometry.get("type") == "MultiPolygon":
        polygons = geometry["coordinates"]
    else:
        raise CityError(f"boundary file {name!r} holds {geometry.get('type')!r}, not a polygon")
    return Polygon(
        name,
        tuple(
            tuple([(float(x), float(y)) for x, y in ring] for ring in polygon)
            for polygon in polygons
        ),
    )


def _boundary(city_id: str, spec: object, directory: Path) -> Boundary:
    if not isinstance(spec, dict):
        raise CityError(f"city {city_id!r}: boundary must be a table")
    kind = spec.get("type")
    if kind == "bbox":
        try:
            return BoundingBox(
                *(float(spec[k]) for k in ("min_lat", "max_lat", "min_lon", "max_lon"))
            )
        except KeyError as missing_key:
            raise CityError(f"city {city_id!r}: boundary lacks {missing_key.args[0]}") from None
    if kind == "geojson":
        if "file" not in spec:
            raise CityError(f"city {city_id!r}: boundary lacks file")
        return read_geojson(directory / str(spec["file"]), str(spec["file"]))
    if kind == "union":
        parts = spec.get("part")
        if not isinstance(parts, list) or not parts:
            raise CityError(f"city {city_id!r}: a union boundary needs parts")
        return Union(tuple(_boundary(city_id, part, directory) for part in parts))
    raise CityError(f"city {city_id!r}: boundary type {kind!r} is not supported")


def _city(entry: dict[str, object], directory: Path) -> City:
    missing = [k for k in ("id", "name", "country", "source", "boundary") if k not in entry]
    if missing:
        raise CityError(f"city {entry.get('id', '?')!r} lacks {', '.join(missing)}")
    city_id = str(entry["id"])
    if not _ID.fullmatch(city_id):
        raise CityError(f"city id {city_id!r} must be lower case letters, digits and hyphens")
    return City(
        id=city_id,
        name=str(entry["name"]),
        country=str(entry["country"]),
        source=str(entry["source"]),
        boundary=_boundary(city_id, entry["boundary"], directory),
    )


def load_cities(path: Path | None = None) -> dict[str, City]:
    """Every city in the file, by id."""
    directory = path.parent / "boundaries" if path else BOUNDARIES_DIR
    with (path or CITIES_FILE).open("rb") as handle:
        entries = tomllib.load(handle).get("city", [])
    cities: dict[str, City] = {}
    for entry in entries:
        city = _city(entry, directory)
        if city.id in cities:
            raise CityError(f"city {city.id!r} is listed twice")
        cities[city.id] = city
    return cities


def get_city(city_id: str, path: Path | None = None) -> City:
    cities = load_cities(path)
    if city_id not in cities:
        raise CityError(f"no city {city_id!r}; known: {', '.join(sorted(cities)) or 'none'}")
    return cities[city_id]
