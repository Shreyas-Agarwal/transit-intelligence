"""Stations -> places (Sprint 08, Objective 1).

A rail station, the tram stop outside it and the bus stops around it are separate stations
unless the feed groups them under one `parent_station`. Counting stations as destinations would
reward a city for having many bus stops, so reachability counts *places*: stations that a
traveller would call one place.

Two stations are joined into one place when either:

* they have the same normalised name and lie within `NAME_RADIUS_M` of each other; or
* the feed links them with a walking transfer shorter than `TRANSFER_RADIUS_M`.

A place is the transitive closure of those links (union-find). That can chain: A joins B and B
joins C although A and C are far apart. `span_m` records the longest distance between two
members of a place so a chain is visible, and nothing is cut: the largest places are looked at
by a person (docs/research/places.md).

`place_id` is the `station_id` of the place's main station (most platforms, then the smallest
id), so it is stable for a snapshot and readable. Places have no identity across snapshots yet.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict

import polars as pl

NAME_RADIUS_M = 500.0
TRANSFER_RADIUS_M = 200.0

_EARTH_M = 6_371_000.0
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

PLACE_COLUMNS = (
    "place_id",
    "place_name",
    "place_lat",
    "place_lon",
    "n_stations",
    "n_stops",
    "span_m",
)
STATION_PLACE_COLUMNS = ("station_id", "place_id")


def normalise_name(name: str | None) -> str:
    """Lower case, no accents, letters and digits only, single spaces.
    'Zürich, Bahnhofplatz' -> 'zurich bahnhofplatz'."""
    if not name:
        return ""
    folded = unicodedata.normalize("NFKD", name.casefold())
    ascii_only = "".join(c for c in folded if not unicodedata.combining(c))
    return _NON_ALNUM.sub(" ", ascii_only).strip()


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_M * math.asin(math.sqrt(a))


class _Sets:
    def __init__(self, n: int) -> None:
        self._parent = list(range(n))

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[max(ra, rb)] = min(ra, rb)


def build_places(
    nodes: pl.DataFrame, transfer_edges: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`(places, station_place)`. Every node is in exactly one place; a node with no
    coordinates or no partner is a place of its own."""
    nodes = nodes.sort("station_id")
    ids: list[str] = nodes["station_id"].to_list()
    index = {sid: i for i, sid in enumerate(ids)}
    names = [normalise_name(n) for n in nodes["station_name"].to_list()]
    lats: list[float | None] = nodes["station_lat"].to_list()
    lons: list[float | None] = nodes["station_lon"].to_list()
    sets = _Sets(len(ids))

    by_name: dict[str, list[int]] = defaultdict(list)
    for i, name in enumerate(names):
        if name and lats[i] is not None and lons[i] is not None:
            by_name[name].append(i)
    for members in by_name.values():
        for a_pos, a in enumerate(members):
            for b in members[a_pos + 1 :]:
                la, lo, lb, ob = lats[a], lons[a], lats[b], lons[b]
                assert la is not None and lo is not None and lb is not None and ob is not None
                if _distance_m(la, lo, lb, ob) <= NAME_RADIUS_M:
                    sets.union(a, b)

    close = transfer_edges.filter(pl.col("distance_m") < TRANSFER_RADIUS_M)
    for source, target in zip(close["source_station_id"], close["target_station_id"], strict=True):
        if source in index and target in index:
            sets.union(index[source], index[target])

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(ids)):
        groups[sets.find(i)].append(i)

    n_stops = nodes["n_stops"].to_list()
    place_rows: list[dict[str, object]] = []
    link_rows: list[dict[str, str]] = []
    for members in groups.values():
        main = min(members, key=lambda i: (-n_stops[i], ids[i]))
        located = [i for i in members if lats[i] is not None and lons[i] is not None]
        lat = sum(lats[i] for i in located) / len(located) if located else None  # type: ignore[misc]
        lon = sum(lons[i] for i in located) / len(located) if located else None  # type: ignore[misc]
        span = 0.0
        for a_pos, a in enumerate(located):
            for b in located[a_pos + 1 :]:
                span = max(span, _distance_m(lats[a], lons[a], lats[b], lons[b]))  # type: ignore[arg-type]
        place_id = ids[main]
        place_rows.append(
            {
                "place_id": place_id,
                "place_name": nodes["station_name"][main],
                "place_lat": lat,
                "place_lon": lon,
                "n_stations": len(members),
                "n_stops": sum(n_stops[i] for i in members),
                "span_m": span,
            }
        )
        link_rows.extend({"station_id": ids[i], "place_id": place_id} for i in members)

    places = pl.DataFrame(
        place_rows,
        schema={
            "place_id": pl.String,
            "place_name": pl.String,
            "place_lat": pl.Float64,
            "place_lon": pl.Float64,
            "n_stations": pl.UInt32,
            "n_stops": pl.UInt32,
            "span_m": pl.Float64,
        },
    ).sort("place_id")
    station_place = pl.DataFrame(
        link_rows, schema={"station_id": pl.String, "place_id": pl.String}
    ).sort("station_id")
    return places, station_place


def places_info(places: pl.DataFrame, station_place: pl.DataFrame) -> dict[str, int]:
    """Counts for the run's diagnostics, and the checks `structure_info` style: every
    station is in exactly one place and every place has a station."""
    if station_place["station_id"].n_unique() != station_place.height:
        raise ValueError("a station is in more than one place")
    if places["place_id"].n_unique() != places.height:
        raise ValueError("duplicate place_id")
    if set(station_place["place_id"].unique()) != set(places["place_id"]):
        raise ValueError("a place has no station, or a station points at no place")
    return {
        "places": places.height,
        "places_with_several_stations": places.filter(pl.col("n_stations") > 1).height,
        "largest_place_stations": max(places["n_stations"].to_list(), default=0),
    }
