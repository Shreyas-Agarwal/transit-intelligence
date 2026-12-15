"""Fetches municipality polygons from swisstopo's swissBOUNDARIES3D into `boundaries/`.

`python tools/fetch_boundaries.py 261 351 ...` (BFS municipality numbers)

One GeoJSON file per municipality, WGS84, named `municipality-<bfs>.geojson`, kept in version
control so a run never needs the network. The geometry is swisstopo's, used under its open-use
terms (source: swisstopo, swissBOUNDARIES3D); `boundaries/README.md` records the edition.
Uses the standard library only.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

API = (
    "https://api3.geo.admin.ch/rest/services/api/MapServer/"
    "ch.swisstopo.swissboundaries3d-gemeinde-flaeche.fill/{bfs}?geometryFormat=geojson&sr=4326"
)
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


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    OUT.mkdir(exist_ok=True)
    for arg in argv:
        bfs = int(arg)
        path = OUT / f"municipality-{bfs}.geojson"
        path.write_text(json.dumps(fetch(bfs), separators=(",", ":")) + "\n")
        print(f"{path.name}: {path.stat().st_size // 1024} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
