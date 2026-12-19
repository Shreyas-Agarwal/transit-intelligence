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


def write_timetable(root: Path, version: str, contract: str = "4") -> None:
    """Line 4 runs A-B on Monday and A-B-C on Tuesday; line 9 runs D-E on Monday, far away."""
    path = root / version
    (path / "service_days").mkdir(parents=True)
    (path / "trip_times").mkdir()
    (path / "contract.json").write_text(json.dumps({"contract_version": contract}))
    tables = {
        "service_days/part=00": {
            "service_id": ["mon", "tue", "night"],
            "date": [MONDAY, TUESDAY, MONDAY],
        },
        "routes": {
            "route_id": ["r4", "r9"],
            "agency_id": ["a", "a"],
            "route_short_name": ["4", "9"],
            "route_long_name": [None, None],
            "mode": ["tram", "bus"],
        },
        "trips": {
            "trip_id": ["t1", "t2", "late", "far"],
            "route_id": ["r4", "r4", "r4", "r9"],
            "service_id": ["mon", "tue", "night", "mon"],
            "trip_headsign": ["Beta", "Gamma", None, "Echo"],
        },
        "stops": {
            "stop_id": ["A:1", "B:1", "B:2", "C:1", "D:1", "E:1"],
            "station_id": ["A", "B", "B", "C", "D", "E"],
        },
        "stations": {
            "station_id": ["A", "B", "C", "D", "E"],
            "station_key": [101, 102, 103, 104, 105],
            "station_name": ["Alpha", "Beta", "Gamma", "Delta", "Echo"],
            "station_lon": [8.50, 8.51, 8.52, 9.50, 9.51],
            "station_lat": [47.37, 47.38, 47.39, 46.37, 46.38],
        },
        "agencies": {"agency_id": ["a"], "agency_name": ["City Transit"]},
        # Journey patterns: 1 is A-B, 2 is A-B-C, 3 is D-E.
        "pattern_stops": {
            "pattern_key": [1, 1, 2, 2, 2, 3, 3],
            "position": [0, 1, 0, 1, 2, 0, 1],
            "stop_id": ["A:1", "B:1", "A:1", "B:2", "C:1", "D:1", "E:1"],
        },
        "trip_times/bucket=00": {
            "trip_id": ["t1", "t2", "late", "far"],
            "pattern_key": [1, 2, 1, 3],
            "arrival_secs": [[None, 200], [None, 190, 300], [None, 86_700], [None, 50]],
            "departure_secs": [[100, 200], [100, 200, 300], [86_100, None], [10, 50]],
        },
    }
    for name, columns in tables.items():
        pl.DataFrame(columns).write_parquet(path / f"{name}.parquet")


def write_city(root: Path, city: str, version: str, inside: list[str]) -> None:
    """The nodes of a city view; stations not listed are boundary stations."""
    path = root / city / version
    path.mkdir(parents=True)
    stations = ["A", "B", "C", "D", "E"]
    pl.DataFrame(
        {
            "station_id": stations,
            "relation": ["inside" if s in inside else "boundary" for s in stations],
        }
    ).write_parquet(path / "nodes.parquet")


REGION = {"min_lat": 47.3, "max_lat": 47.4, "min_lon": 8.4, "max_lon": 8.6}


def write_export(root: Path) -> None:
    """What `export_web` leaves for the city `gamma`, which is listed before `alpha`."""
    (root / "gamma").mkdir(parents=True)
    (root / "gamma" / "nodes.parquet").write_bytes(b"PAR1")
    (root / "gamma" / "secret.txt").write_text("not a map file")
    cities = [
        {
            "id": "gamma",
            "name": "Gamma City",
            "country": "CH",
            "region": REGION,
            "analysis": True,
            "delays": False,
        }
    ]
    (root / "cities.json").write_text(json.dumps({"cities": cities}))


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GTFS_S_SILVER_CITY_DIR", str(tmp_path / "city"))
    monkeypatch.setenv("GTFS_S_WEB_DATA_DIR", str(tmp_path / "web"))
    write_export(tmp_path / "web")
    write_timetable(tmp_path / "static", "feed_1")
    write_timetable(tmp_path / "static", "feed_2")
    write_timetable(tmp_path / "static", "feed_0_old_contract", contract="3")
    for version in ("feed_1", "feed_2"):
        write_city(tmp_path / "city", "alpha", version, ["A", "B"])
        write_city(tmp_path / "city", "gamma", version, ["C"])
    # A city that has only been built for the older timetable.
    write_city(tmp_path / "city", "delta", "feed_1", ["D", "E"])
    return TestClient(app)


def test_lists_readable_timetables_newest_first(client):
    listed = client.get("/api/timetables").json()
    assert [t["version"] for t in listed] == ["feed_2", "feed_1"]
    assert listed[0]["first_date"] == "2026-12-07"
    assert listed[0]["last_date"] == "2026-12-08"


def test_compares_two_days(client):
    body = client.get(
        "/api/compare", params={"city": "alpha", "old": str(MONDAY), "new": str(TUESDAY)}
    ).json()
    assert body["old"] == {"date": "2026-12-07", "timetable": "feed_2", "trips": 2}
    (line,) = body["lines"]
    assert line["status"] == "route_changed"
    assert line["operator"] == "City Transit"
    names = [s["name"] for s in body["stations"]]
    assert [names[i] for i in line["stations_gained"]] == ["Gamma"]
    assert [[names[a], names[b]] for a, b in line["segments_gained"]] == [["Beta", "Gamma"]]


def test_a_publication_can_be_named(client):
    params = {"city": "alpha", "old": str(MONDAY), "new": str(MONDAY), "old_timetable": "feed_1"}
    body = client.get("/api/compare", params=params).json()
    assert (body["old"]["timetable"], body["new"]["timetable"]) == ("feed_1", "feed_2")
    assert body["lines"][0]["status"] == "unchanged"


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"city": "alpha", "old": "2020-01-01", "new": "2026-12-08"}, 422),
        ({"city": "alpha", "old": "nonsense", "new": "2026-12-08"}, 422),
        (
            {"city": "alpha", "old": "2026-12-07", "new": "2026-12-08", "old_timetable": "../etc"},
            404,
        ),
        ({"old": "2026-12-07", "new": "2026-12-08"}, 422),
        ({"city": "nowhere", "old": "2026-12-07", "new": "2026-12-08"}, 404),
        ({"city": "../etc", "old": "2026-12-07", "new": "2026-12-08"}, 404),
    ],
)
def test_bad_requests_are_refused(client, params, status):
    assert client.get("/api/compare", params=params).status_code == status


def test_a_day_of_vehicles_includes_last_nights(client):
    body = client.get("/api/vehicles", params={"city": "alpha", "date": str(TUESDAY)}).json()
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
    response = TestClient(app).get("/api/compare?city=alpha&old=2026-12-07&new=2026-12-08")
    assert response.status_code == 503


def test_lists_the_cities_and_their_timetables(client):
    both = ["feed_2", "feed_1"]
    assert client.get("/api/cities").json() == [
        {
            "id": "gamma",
            "name": "Gamma City",
            "region": REGION,
            "analysis": True,
            "delays": False,
            "timetables": both,
        },
        {
            "id": "alpha",
            "name": None,
            "region": None,
            "analysis": False,
            "delays": False,
            "timetables": both,
        },
        {
            "id": "delta",
            "name": None,
            "region": None,
            "analysis": False,
            "delays": False,
            "timetables": ["feed_1"],
        },
    ]


def test_a_city_has_only_the_trips_that_call_inside_it(client):
    body = client.get("/api/vehicles", params={"city": "alpha", "date": str(MONDAY)}).json()
    assert body["city"] == "alpha"
    assert [line["line"] for line in body["lines"]] == ["4"]
    assert "Delta" not in [s["name"] for s in body["stations"]]
    gamma = client.get("/api/vehicles", params={"city": "gamma", "date": str(MONDAY)}).json()
    assert gamma["trips"] == []
    # Only the pattern that calls at C, whole: its calls outside the city stay.
    tuesday = client.get("/api/vehicles", params={"city": "gamma", "date": str(TUESDAY)}).json()
    (trip,) = tuesday["trips"]
    assert [tuesday["stations"][i]["name"] for i in trip["stops"]] == ["Alpha", "Beta", "Gamma"]


def test_another_city_has_its_own_lines(client):
    params = {"city": "delta", "date": str(MONDAY), "timetable": "feed_1"}
    body = client.get("/api/vehicles", params=params).json()
    assert [line["line"] for line in body["lines"]] == ["9"]


def test_a_city_without_a_view_of_the_timetable_says_what_to_run(client):
    response = client.get("/api/vehicles", params={"city": "delta", "date": str(MONDAY)})
    assert response.status_code == 503
    assert "city_view delta --version feed_2" in response.json()["detail"]


def test_a_city_serves_its_exported_map_files(client):
    response = client.get("/api/cities/gamma/files/nodes.parquet")
    assert (response.status_code, response.content) == (200, b"PAR1")


@pytest.mark.parametrize(
    "path",
    [
        "/api/cities/gamma/files/secret.txt",  # not a map file
        "/api/cities/gamma/files/edges.parquet",  # not exported
        "/api/cities/alpha/files/nodes.parquet",  # a city that was not exported
        "/api/cities/..%2Fgamma/files/nodes.parquet",
    ],
)
def test_nothing_else_is_served(client, path):
    assert client.get(path).status_code == 404


def test_the_trips_on_each_link_of_a_day(client):
    body = client.get("/api/network", params={"city": "alpha", "date": str(TUESDAY)}).json()
    assert (body["city"], body["timetable"]) == ("alpha", "feed_2")
    # Stations are named by their keys, as the export has them.
    assert body["links"] == [
        {"source": 101, "target": 102, "mode": "tram", "trips": 1},
        {"source": 102, "target": 103, "mode": "tram", "trips": 1},
    ]
    monday = client.get("/api/network", params={"city": "alpha", "date": str(MONDAY)}).json()
    # Two trips A-B; the bus D-E is no part of the city.
    assert monday["links"] == [{"source": 101, "target": 102, "mode": "tram", "trips": 2}]
    gamma = client.get("/api/network", params={"city": "gamma", "date": str(MONDAY)}).json()
    assert gamma["links"] == []
