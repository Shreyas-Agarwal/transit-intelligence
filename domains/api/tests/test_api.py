"""The endpoints over small Silver files with the real column names."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from transit_api.main import app

MONDAY = dt.date(2026, 12, 7)
TUESDAY = dt.date(2026, 12, 8)


def write_timetable(root: Path, version: str, contract: str = "3") -> None:
    """Line 4 runs A-B on Monday and A-B-C on Tuesday."""
    path = root / version
    path.mkdir(parents=True)
    (path / "contract.json").write_text(json.dumps({"contract_version": contract}))
    tables = {
        "service_days": {"service_id": ["mon", "tue", "night"], "date": [MONDAY, TUESDAY, MONDAY]},
        "routes": {
            "route_id": ["r4"],
            "agency_id": ["a"],
            "route_short_name": ["4"],
            "route_long_name": [None],
            "mode": ["tram"],
        },
        "trips": {
            "trip_id": ["t1", "t2", "late"],
            "route_id": ["r4", "r4", "r4"],
            "service_id": ["mon", "tue", "night"],
            "trip_headsign": ["Beta", "Gamma", None],
        },
        "stop_times": {
            "trip_id": ["t1", "t1", "t2", "t2", "t2", "late", "late"],
            "stop_id": ["A:1", "B:1", "A:1", "B:2", "C:1", "A:1", "B:1"],
            "stop_sequence": [1, 2, 1, 2, 3, 1, 2],
            "arrival_secs": [None, 200, None, 190, 300, None, 86_700],
            "departure_secs": [100, 200, 100, 200, 300, 86_100, None],
        },
        "stops": {"stop_id": ["A:1", "B:1", "B:2", "C:1"], "station_id": ["A", "B", "B", "C"]},
        "stations": {
            "station_id": ["A", "B", "C"],
            "station_name": ["Alpha", "Beta", "Gamma"],
            "station_lon": [8.50, 8.51, 8.52],
            "station_lat": [47.37, 47.38, 47.39],
        },
        "agencies": {"agency_id": ["a"], "agency_name": ["City Transit"]},
    }
    for name, columns in tables.items():
        pl.DataFrame(columns).write_parquet(path / f"{name}.parquet")


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path))
    write_timetable(tmp_path, "feed_1")
    write_timetable(tmp_path, "feed_2")
    write_timetable(tmp_path, "feed_0_old_contract", contract="2")
    return TestClient(app)


def test_lists_readable_timetables_newest_first(client):
    listed = client.get("/api/timetables").json()
    assert [t["version"] for t in listed] == ["feed_2", "feed_1"]
    assert listed[0]["first_date"] == "2026-12-07"
    assert listed[0]["last_date"] == "2026-12-08"


def test_compares_two_days(client):
    body = client.get("/api/compare", params={"old": str(MONDAY), "new": str(TUESDAY)}).json()
    assert body["old"] == {"date": "2026-12-07", "timetable": "feed_2", "trips": 2}
    (line,) = body["lines"]
    assert line["status"] == "route_changed"
    assert line["operator"] == "City Transit"
    names = [s["name"] for s in body["stations"]]
    assert [names[i] for i in line["stations_gained"]] == ["Gamma"]
    assert [[names[a], names[b]] for a, b in line["segments_gained"]] == [["Beta", "Gamma"]]


def test_a_publication_can_be_named(client):
    params = {"old": str(MONDAY), "new": str(MONDAY), "old_timetable": "feed_1"}
    body = client.get("/api/compare", params=params).json()
    assert (body["old"]["timetable"], body["new"]["timetable"]) == ("feed_1", "feed_2")
    assert body["lines"][0]["status"] == "unchanged"


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"old": "2020-01-01", "new": "2026-12-08"}, 422),
        ({"old": "nonsense", "new": "2026-12-08"}, 422),
        ({"old": "2026-12-07", "new": "2026-12-08", "old_timetable": "../etc"}, 404),
    ],
)
def test_bad_requests_are_refused(client, params, status):
    assert client.get("/api/compare", params=params).status_code == status


def test_a_day_of_vehicles_includes_last_nights(client):
    body = client.get("/api/vehicles", params={"date": str(TUESDAY)}).json()
    names = [s["name"] for s in body["stations"]]
    assert body["lines"] == [{"mode": "tram", "line": "4", "operator": "City Transit"}]
    night, morning = sorted(body["trips"], key=lambda t: t["departures"][0])
    # Left at 23:55 on Monday, arrives at 00:05 on Tuesday.
    assert (night["departures"][0], night["arrivals"][-1]) == (-300, 300)
    assert [names[i] for i in morning["stops"]] == ["Alpha", "Beta", "Gamma"]
    assert morning["arrivals"] == [100, 190, 300]
    assert morning["departures"] == [100, 200, 300]


def test_missing_data_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "absent"))
    response = TestClient(app).get("/api/compare?old=2026-12-07&new=2026-12-08")
    assert response.status_code == 503
