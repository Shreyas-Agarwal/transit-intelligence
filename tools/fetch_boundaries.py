"""Fetches municipality polygons from swisstopo's swissBOUNDARIES3D into `boundaries/`.

`python tools/fetch_boundaries.py 261 351 ...` (BFS municipality numbers), `country` for
the whole of Switzerland, `cantons` for the 26 cantons (`canton-<abbreviation>.geojson`,
simplified to about 200 m, with the canton number, abbreviation and name), or `municipalities` for
every current municipality in one file (`municipalities-ch.geojson`, about 200 m).

One GeoJSON file per municipality, WGS84, named `municipality-<bfs>.geojson`, kept in version
control so a run never needs the network. The country is `country-ch.geojson`, simplified to
about 500 m (Douglas-Peucker), since a position is tested against every vertex of it. The geometry is swisstopo's, used under its open-use
terms (source: swisstopo, swissBOUNDARIES3D); `boundaries/README.md` records the edition.
Uses the standard library only.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API = (
    "https://api3.geo.admin.ch/rest/services/api/MapServer/"
    "ch.swisstopo.swissboundaries3d-gemeinde-flaeche.fill/{bfs}?geometryFormat=geojson&sr=4326"
)
COUNTRY_API = (
    "https://api3.geo.admin.ch/rest/services/api/MapServer/"
    "ch.swisstopo.swissboundaries3d-land-flaeche.fill/CH?geometryFormat=geojson&sr=4326"
)
CANTON_API = (
    "https://api3.geo.admin.ch/rest/services/api/MapServer/"
    "ch.swisstopo.swissboundaries3d-kanton-flaeche.fill/{number}?geometryFormat=geojson&sr=4326"
)
# In degrees: about 500 m.
TOLERANCE = 0.005
# About 200 m, for cantons: a position is tested against every vertex.
CANTON_TOLERANCE = 0.002
# The BFS numbers of Swiss municipalities run from 1 to just under 7000, with gaps.
BFS_RANGE = range(1, 7000)
OUT = Path(__file__).resolve().parents[1] / "domains" / "ingestion" / "transform" / "boundaries"


def fetch(bfs: int) -> dict[str, object]:
    with urllib.request.urlopen(API.format(bfs=bfs), timeout=60) as response:  # noqa: S310
        feature = json.load(response)["feature"]
    geometry = feature["geometry"]
    if geometry["type"] not in ("Polygon", "MultiPolygon"):
        raise SystemExit(f"municipality {bfs}: unexpected geometry {geometry['type']}")
    return {
        "type": "Feature",
        "properties": {"bfs": bfs, "source": "swisstopo swissBOUNDARIES3D"},
        "geometry": geometry,
    }


def _distance(point: list[float], a: list[float], b: list[float]) -> float:
    """From `point` to the segment `a`-`b`."""
    (x, y), (x1, y1), (x2, y2) = point[:2], a[:2], b[:2]
    dx, dy = x2 - x1, y2 - y1
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length))
    return ((x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2) ** 0.5


def simplify(line: list[list[float]], tolerance: float) -> list[list[float]]:
    """Douglas-Peucker, without recursion (a ring can have tens of thousands of points)."""
    keep = {0, len(line) - 1}
    pending = [(0, len(line) - 1)]
    while pending:
        first, last = pending.pop()
        far, at = 0.0, -1
        for i in range(first + 1, last):
            d = _distance(line[i], line[first], line[last])
            if d > far:
                far, at = d, i
        if far > tolerance:
            keep.add(at)
            pending += [(first, at), (at, last)]
    return [line[i] for i in sorted(keep)]


def fetch_country() -> dict[str, object]:
    with urllib.request.urlopen(COUNTRY_API, timeout=300) as response:  # noqa: S310
        geometry = json.load(response)["feature"]["geometry"]
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    simplified = []
    for polygon in polygons:
        rings = [simplify(ring, TOLERANCE) for ring in polygon]
        # A ring that shrinks to a sliver is dropped, and a polygon without its outer ring with it.
        rings = [[[round(x, 5), round(y, 5)] for x, y, *_ in ring] for ring in rings if len(ring) >= 4]
        if rings:
            simplified.append(rings)
    return {
        "type": "Feature",
        "properties": {"source": "swisstopo swissBOUNDARIES3D", "tolerance_deg": TOLERANCE},
        "geometry": {"type": "MultiPolygon", "coordinates": simplified},
    }


def fetch_canton(number: int) -> tuple[str, dict[str, object]]:
    with urllib.request.urlopen(CANTON_API.format(number=number), timeout=300) as response:  # noqa: S310
        feature = json.load(response)["feature"]
    geometry = feature["geometry"]
    polygons = (
        geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    )
    simplified = []
    for polygon in polygons:
        rings = [simplify(ring, CANTON_TOLERANCE) for ring in polygon]
        rings = [
            [[round(x, 5), round(y, 5)] for x, y, *_ in ring] for ring in rings if len(ring) >= 4
        ]
        if rings:
            simplified.append(rings)
    properties = feature["properties"]
    ak = str(properties["ak"])
    return ak, {
        "type": "Feature",
        "properties": {
            "number": number,
            "ak": ak,
            "name": properties["name"],
            "source": "swisstopo swissBOUNDARIES3D",
            "tolerance_deg": CANTON_TOLERANCE,
        },
        "geometry": {"type": "MultiPolygon", "coordinates": simplified},
    }


def fetch_municipality(bfs: int) -> dict[str, object] | None:
    """The current municipality with this BFS number, simplified, or `None` if there is none."""
    try:
        with urllib.request.urlopen(API.format(bfs=bfs), timeout=120) as response:  # noqa: S310
            feature = json.load(response)["feature"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    properties = feature["properties"]
    if not properties.get("is_current_jahr") or properties.get("objektart_lookup") != "gemeindegebiet":
        return None
    geometry = feature["geometry"]
    polygons = (
        geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    )
    simplified = []
    for polygon in polygons:
        rings = [simplify(ring, CANTON_TOLERANCE) for ring in polygon]
        rings = [
            [[round(x, 5), round(y, 5)] for x, y, *_ in ring] for ring in rings if len(ring) >= 4
        ]
        if rings:
            simplified.append(rings)
    return {
        "type": "Feature",
        "properties": {
            "bfs": bfs,
            "name": properties["gemname"],
            "canton": properties["kanton"],
            "area_ha": properties["gemflaeche"],
            "year": properties["jahr"],
        },
        "geometry": {"type": "MultiPolygon", "coordinates": simplified},
    }


def fetch_municipalities() -> dict[str, object]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = [f for f in pool.map(fetch_municipality, BFS_RANGE) if f is not None]
    return {
        "type": "FeatureCollection",
        "properties": {"source": "swisstopo swissBOUNDARIES3D", "tolerance_deg": CANTON_TOLERANCE},
        "features": found,
    }


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    OUT.mkdir(exist_ok=True)
    for arg in argv:
        if arg == "cantons":
            for number in range(1, 27):
                ak, feature = fetch_canton(number)
                path = OUT / f"canton-{ak}.geojson"
                path.write_text(json.dumps(feature, separators=(",", ":"), ensure_ascii=False) + "\n")
                print(f"{path.name}: {path.stat().st_size // 1024} kB")
            continue
        if arg == "municipalities":
            collection = fetch_municipalities()
            path = OUT / "municipalities-ch.geojson"
            path.write_text(json.dumps(collection, separators=(",", ":"), ensure_ascii=False) + "\n")
            print(f"{path.name}: {len(collection['features'])} municipalities, {path.stat().st_size // 1024} kB")  # type: ignore[arg-type]
            continue
        if arg == "country":
            path = OUT / "country-ch.geojson"
            path.write_text(json.dumps(fetch_country(), separators=(",", ":")) + "\n")
            print(f"{path.name}: {path.stat().st_size // 1024} kB")
            continue
        bfs = int(arg)
        path = OUT / f"municipality-{bfs}.geojson"
        path.write_text(json.dumps(fetch(bfs), separators=(",", ":")) + "\n")
        print(f"{path.name}: {path.stat().st_size // 1024} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
