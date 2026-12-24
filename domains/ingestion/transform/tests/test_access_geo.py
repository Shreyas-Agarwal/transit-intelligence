from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from ingestion.transform.access_geo import locate_municipality


def _square(bfs: int, name: str, x0: float, x1: float) -> dict[str, object]:
    ring = [[x0, 46.0], [x1, 46.0], [x1, 47.0], [x0, 47.0], [x0, 46.0]]
    return {
        "type": "Feature",
        "properties": {"bfs": bfs, "name": name, "canton": "BE"},
        "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]},
    }


def test_each_position_in_switzerland_gets_its_municipality(tmp_path: Path) -> None:
    path = tmp_path / "municipalities.geojson"
    # Two squares with a gap of 0.1 degrees between them
    path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [_square(1, "West", 7.0, 8.0), _square(2, "East", 8.1, 9.0)],
            }
        )
    )
    lat = pl.Series([46.5, 46.5, 46.5, 46.5, 40.0])
    lon = pl.Series([7.5, 8.5, 8.04, 8.07, 7.5])
    in_switzerland = pl.Series([True, True, True, True, False])
    found = locate_municipality(lat, lon, in_switzerland, path)
    # In the gap the nearer one wins; outside Switzerland there is none
    assert found.to_list() == [1, 2, 1, 2, None]
