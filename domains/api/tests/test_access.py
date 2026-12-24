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
    words = line.split()
    station = int(words[0])
    if "--disruption" in sys.argv:
        print(json.dumps({{"station": station, "depart": 43200,
                           "places": [[1, 1800]]}}), flush=True)
        continue
    if len(words) == 3:  # a mode mask: only place 0 is left
        print(json.dumps({{"station": station, "depart": 43200,
                           "places": [[0, int(words[2])]]}}), flush=True)
    elif station >= 3:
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
    for date in ("2027-01-19", "2027-01-24"):
        (tmp_path / "access" / "snap" / "timetable" / date).mkdir(parents=True)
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
                "closed": [{"slug": "a-b"}, {"slug": "c"}],
                "timetable": "snap/timetable/2027-01-19",
                "grid": {
                    "days": {"weekday": "2027-01-19", "sunday": "2027-01-24"},
                    "times": ["06:00", "12:00"],
                },
                "without": {"bus": 600},
            }
        )
    )
    (web / "access" / "stations.json").write_text('{"count":0}')
    for name in (
        "figures.json",
        "temporal.json",
        "temporal_stations.json",
        "municipalities.json",
        "frequency.json",
        "modes.json",
        "modes_stations.json",
        "closures.json",
        "closures_stations.json",
    ):
        (web / "access" / name).write_text("{}")
    access._places.cache_clear()
    yield tmp_path
    for engine in access._engines.values():
        engine.close()
    access._engines.clear()


def test_serves_an_exported_file(data: Path) -> None:
    response = TestClient(app).get("/api/access/stations.json")
    assert response.status_code == 200
    assert response.json() == {"count": 0}


def test_serves_the_temporal_files(data: Path) -> None:
    client = TestClient(app)
    for name in (
        "figures.json",
        "temporal.json",
        "temporal_stations.json",
        "municipalities.json",
        "frequency.json",
        "modes.json",
        "modes_stations.json",
        "closures.json",
        "closures_stations.json",
    ):
        assert client.get(f"/api/access/{name}").status_code == 200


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


def test_serves_the_values_of_a_cell_of_the_grid_and_no_other_name(data: Path) -> None:
    folder = data / "web" / "access"
    (folder / "cells_r7_sunday_0600.json").write_text('{"r60":[1]}')
    (folder / "cells_r7_monday_0600.json").write_text("{}")
    client = TestClient(app)
    assert client.get("/api/access/cells_r7_sunday_0600.json").json() == {"r60": [1]}
    assert client.get("/api/access/cells_r7_monday_0600.json").status_code == 404
    assert client.get("/api/access/cells_r7_sunday_0900.json").status_code == 404


def test_each_day_has_its_own_engine_and_the_answer_names_the_choice(data: Path) -> None:
    client = TestClient(app)
    weekday = client.get("/api/access/origin", params={"station": 1}).json()
    sunday = client.get(
        "/api/access/origin", params={"station": 1, "day": "sunday", "time": "06:00"}
    ).json()
    assert (weekday["day"], weekday["depart"], weekday["date"]) == (
        "weekday",
        "12:00",
        "2027-01-19",
    )
    assert (sunday["day"], sunday["depart"], sunday["date"]) == ("sunday", "06:00", "2027-01-24")
    assert len(access._engines) == 2


def test_a_day_or_time_outside_the_grid_is_refused(data: Path) -> None:
    client = TestClient(app)
    assert (
        client.get("/api/access/origin", params={"station": 1, "day": "monday"}).status_code == 422
    )
    assert (
        client.get("/api/access/origin", params={"station": 1, "time": "03:30"}).status_code == 422
    )


def test_a_mode_can_be_removed_at_the_baseline(data: Path) -> None:
    client = TestClient(app)
    body = client.get("/api/access/origin", params={"station": 1, "without": "bus"}).json()
    # The stand-in answers with the mask it was given: 600 seconds, 10 minutes.
    assert body["without"] == "bus"
    assert [(p["name"], p["minutes"]) for p in body["places"]] == [("Bern", 10.0)]
    assert client.get("/api/access/origin", params={"station": 1}).json()["without"] is None


def test_a_mode_removed_elsewhere_or_unknown_is_refused(data: Path) -> None:
    client = TestClient(app)
    for params in (
        {"without": "plane"},
        {"without": "bus", "time": "06:00"},
        {"without": "bus", "day": "sunday"},
    ):
        response = client.get("/api/access/origin", params={"station": 1, **params})
        assert response.status_code == 422


def test_serves_the_values_without_a_mode(data: Path) -> None:
    folder = data / "web" / "access"
    (folder / "cells_r7_no_bus.json").write_text('{"r60":[0]}')
    (folder / "cells_r7_no_plane.json").write_text("{}")
    client = TestClient(app)
    assert client.get("/api/access/cells_r7_no_bus.json").json() == {"r60": [0]}
    assert client.get("/api/access/cells_r7_no_plane.json").status_code == 404


def test_a_corridor_can_be_closed_at_the_baseline(data: Path) -> None:
    client = TestClient(app)
    whole = client.get("/api/access/origin", params={"station": 1}).json()
    shut = client.get("/api/access/origin", params={"station": 1, "closed": "a-b"}).json()
    # The stand-in leaves only place 1 when it is started with a disruption.
    assert (whole["closed"], len(whole["places"])) == (None, 2)
    assert shut["closed"] == "a-b"
    assert [p["name"] for p in shut["places"]] == ["Thun"]


def test_one_disrupted_timetable_is_kept_at_a_time(data: Path) -> None:
    client = TestClient(app)
    for params in ({}, {"closed": "a-b"}, {"closed": "c"}, {"closed": "a-b"}, {}):
        response = client.get("/api/access/origin", params={"station": 1, **params})
        assert response.status_code == 200
    names = [d.parent.name if d else None for _, d in access._engines]
    assert names == [None, "a-b"]


def test_a_closure_elsewhere_or_unknown_or_with_a_mode_is_refused(data: Path) -> None:
    client = TestClient(app)
    for params in (
        {"closed": "../secret"},
        {"closed": "a-b", "time": "06:00"},
        {"closed": "a-b", "without": "bus"},
    ):
        response = client.get("/api/access/origin", params={"station": 1, **params})
        assert response.status_code == 422


def test_serves_the_values_of_a_closure(data: Path) -> None:
    folder = data / "web" / "access"
    (folder / "cells_r7_closed_a-b.json").write_text('{"r60":[0]}')
    (folder / "cells_r7_closed_A.json").write_text("{}")
    client = TestClient(app)
    assert client.get("/api/access/cells_r7_closed_a-b.json").json() == {"r60": [0]}
    assert client.get("/api/access/cells_r7_closed_A.json").status_code == 404
