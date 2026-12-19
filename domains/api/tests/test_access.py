"""The Access endpoints: the exported files, and the live question to the engine, here a stand-in
that speaks the same lines as `access serve`."""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from transit_api import access
from transit_api.main import app

FAKE_ENGINE = """#!{python}
import json, sys
print(json.dumps({{"ready": True, "stations": 3}}), flush=True)
for line in sys.stdin:
    station = int(line.split()[0])
    if station >= 3:
        print(json.dumps({{"error": "unknown station"}}), flush=True)
    else:
        print(json.dumps({{"station": station, "depart": 43200,
                           "places": [[1, 1800], [0, 600], [7, 60]]}}), flush=True)
"""


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    web = tmp_path / "web"
    (web / "access").mkdir(parents=True)
    monkeypatch.setenv("GTFS_S_WEB_DATA_DIR", str(web))
    monkeypatch.setenv("GTFS_S_SILVER_ACCESS_DIR", str(tmp_path / "access"))
    dataset = tmp_path / "access" / "snap" / "reachability" / "2027-01-19" / "1200"
    dataset.mkdir(parents=True)
    pl.DataFrame(
        {
            "place_idx": [0, 1],
            "place_name": ["Bern", "Thun"],
            "place_lat": [46.95, 46.76],
            "place_lon": [7.44, 7.63],
        }
    ).write_parquet(dataset / "places.parquet")
    (tmp_path / "access" / "snap" / "timetable" / "2027-01-19").mkdir(parents=True)
    binary = tmp_path / "access-bin"
    binary.write_text(FAKE_ENGINE.format(python=sys.executable))
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("ACCESS_BIN", str(binary))
    (web / "access" / "index.json").write_text(
        json.dumps(
            {
                "snapshot": "snap",
                "date": "2027-01-19",
                "time": "12:00",
                "depart_secs": 43200,
                "timetable": "snap/timetable/2027-01-19",
            }
        )
    )
    (web / "access" / "stations.json").write_text('{"count":0}')
    access._places.cache_clear()
    yield tmp_path
    for engine in access._engines.values():
        engine.close()
    access._engines.clear()


def test_serves_an_exported_file(data: Path) -> None:
    response = TestClient(app).get("/api/access/stations.json")
    assert response.status_code == 200
    assert response.json() == {"count": 0}


def test_serves_nothing_else(data: Path) -> None:
    (data / "web" / "access" / "secret.json").write_text("{}")
    client = TestClient(app)
    assert client.get("/api/access/secret.json").status_code == 404
    assert client.get("/api/access/hexagons_r7.json").status_code == 404


def test_the_places_from_an_origin_are_named_and_ordered(data: Path) -> None:
    response = TestClient(app).get("/api/access/origin", params={"station": 1})
    assert response.status_code == 200
    body = response.json()
    assert body["depart"] == "12:00"
    # place 7 is not in the places table and is left out
    assert body["places"] == [
        {"name": "Bern", "lat": 46.95, "lon": 7.44, "minutes": 10.0},
        {"name": "Thun", "lat": 46.76, "lon": 7.63, "minutes": 30.0},
    ]


def test_the_engine_is_started_once(data: Path) -> None:
    client = TestClient(app)
    for station in (0, 1, 2):
        assert client.get("/api/access/origin", params={"station": station}).status_code == 200
    assert len(access._engines) == 1


def test_an_unknown_station_is_not_found(data: Path) -> None:
    assert TestClient(app).get("/api/access/origin", params={"station": 99}).status_code == 404


def test_a_missing_engine_is_unavailable(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACCESS_BIN", str(data / "not-built"))
    response = TestClient(app).get("/api/access/origin", params={"station": 0})
    assert response.status_code == 503
    assert "not built" in response.json()["detail"]


def test_without_an_export_the_origin_is_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GTFS_S_WEB_DATA_DIR", str(tmp_path))
    assert TestClient(app).get("/api/access/origin", params={"station": 0}).status_code == 404
