"""The list of cities (`cities.toml`) and what a city is: an id, a name, a source and a boundary.

A city is a view over the national network (`city_view.py`), so nothing here touches Silver.
The boundary is a bounding box for now; a polygon arrives in Sprint 08.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import polars as pl

CITIES_FILE = Path(__file__).resolve().parents[2] / "cities.toml"
_ID = re.compile(r"[a-z0-9][a-z0-9-]*")


class CityError(ValueError):
    """`cities.toml` is malformed, or a city is unknown."""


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
        """True where the position in columns `lat` and `lon` is inside the box."""
        return (
            pl.col(lat).is_between(self.min_lat, self.max_lat)
            & pl.col(lon).is_between(self.min_lon, self.max_lon)
        ).fill_null(False)


@dataclass(frozen=True)
class City:
    id: str
    name: str
    country: str
    source: str
    boundary: BoundingBox


def _city(entry: dict[str, object]) -> City:
    missing = [k for k in ("id", "name", "country", "source", "boundary") if k not in entry]
    if missing:
        raise CityError(f"city {entry.get('id', '?')!r} lacks {', '.join(missing)}")
    city_id = str(entry["id"])
    if not _ID.fullmatch(city_id):
        raise CityError(f"city id {city_id!r} must be lower case letters, digits and hyphens")
    boundary = entry["boundary"]
    if not isinstance(boundary, dict) or boundary.get("type") != "bbox":
        kind = boundary.get("type") if isinstance(boundary, dict) else boundary
        raise CityError(f"city {city_id!r}: boundary type {kind!r} is not supported, use bbox")
    try:
        box = BoundingBox(
            *(float(boundary[k]) for k in ("min_lat", "max_lat", "min_lon", "max_lon"))
        )
    except KeyError as missing_key:
        raise CityError(f"city {city_id!r}: boundary lacks {missing_key.args[0]}") from None
    return City(
        id=city_id,
        name=str(entry["name"]),
        country=str(entry["country"]),
        source=str(entry["source"]),
        boundary=box,
    )


def load_cities(path: Path | None = None) -> dict[str, City]:
    """Every city in the file, by id."""
    with (path or CITIES_FILE).open("rb") as handle:
        entries = tomllib.load(handle).get("city", [])
    cities: dict[str, City] = {}
    for entry in entries:
        city = _city(entry)
        if city.id in cities:
            raise CityError(f"city {city.id!r} is listed twice")
        cities[city.id] = city
    return cities


def get_city(city_id: str, path: Path | None = None) -> City:
    cities = load_cities(path)
    if city_id not in cities:
        raise CityError(f"no city {city_id!r}; known: {', '.join(sorted(cities)) or 'none'}")
    return cities[city_id]
