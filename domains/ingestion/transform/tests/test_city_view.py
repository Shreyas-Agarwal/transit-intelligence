from __future__ import annotations

import polars as pl
import pytest

import ingestion.transform.validate as validate_module
from ingestion.transform.city import BoundingBox, City
from ingestion.transform.city_view import (
    CityViewError,
    build_city_view,
    city_view,
    read_city_view,
)
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC

from .conftest import write_snapshot

VERSION = "gtfs_fp2026_20260805"
CITY = City("testville", "Testville", "CH", SRC, BoundingBox(47.0, 47.1, 8.0, 8.1))

# A and B are inside the box. C is outside and a trip from the city calls there. D is outside
# and only a trip that never enters the city calls there. E and F are far away and unrelated.
STOPS = {
    "A": ("A", 47.05, 8.05),
    "B": ("B", 47.06, 8.06),
    "C": ("C", 47.30, 8.30),
    "D": ("D", 47.40, 8.40),
    "E": ("E", 46.00, 7.00),
    "F": ("F", 46.10, 7.10),
}
TRIPS = {
    # city trips: one weekday service, one weekend-only
    "T1": ("R1", "WEEK", ["A", "B", "C"]),
    "T2": ("R1", "WEEK", ["A", "B", "C"]),
    "T3": ("R1", "SUN", ["C", "B", "A"]),
    # never enters the city, though it also runs between C and D
    "T4": ("R1", "WEEK", ["C", "D"]),
    "T5": ("R1", "WEEK", ["E", "F"]),
}


def _tables() -> dict[str, pl.DataFrame]:
    events = [
        (trip, stop, i + 1, f"{8 + i:02d}:00:00")
        for trip, (_, _, stops) in TRIPS.items()
        for i, stop in enumerate(stops)
    ]
    return {
        "stops": pl.DataFrame(
            {
                "stop_id": list(STOPS),
                "stop_name": [v[0] for v in STOPS.values()],
                "stop_lat": [v[1] for v in STOPS.values()],
                "stop_lon": [v[2] for v in STOPS.values()],
            }
        ),
        "routes": pl.DataFrame({"route_id": ["R1"], "route_type": ["2"]}),
        "trips": pl.DataFrame(
            {
                "trip_id": list(TRIPS),
                "route_id": [v[0] for v in TRIPS.values()],
                "service_id": [v[1] for v in TRIPS.values()],
            }
        ),
        "stop_times": pl.DataFrame(
            {
                "trip_id": [e[0] for e in events],
                "stop_id": [e[1] for e in events],
                "stop_sequence": [e[2] for e in events],
                "arrival_time": [e[3] for e in events],
                "departure_time": [e[3] for e in events],
            }
        ),
        "calendar": pl.DataFrame(
            {
                "service_id": ["WEEK", "SUN"],
                "monday": ["1", "0"],
                "tuesday": ["1", "0"],
                "wednesday": ["1", "0"],
                "thursday": ["1", "0"],
                "friday": ["1", "0"],
                "saturday": ["0", "0"],
                "sunday": ["0", "1"],
                "start_date": ["20260803", "20260803"],  # a Monday
                "end_date": ["20260816", "20260816"],  # two full weeks
            }
        ),
    }


@pytest.fixture
def snapshot(bronze_root, silver_root, graph_root, tmp_path, monkeypatch):
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    monkeypatch.setenv("GTFS_S_SILVER_DIAGNOSTICS_DIR", str(tmp_path / "silver" / "diagnostics"))
    monkeypatch.setenv("GTFS_S_SILVER_CITY_DIR", str(tmp_path / "silver" / "city"))
    path = write_snapshot(bronze_root, VERSION, _tables())
    result = transform_snapshot(Snapshot(version=VERSION, path=path))
    assert result.graph_path is not None
    return result


def _stations(frame: pl.DataFrame, relation: str) -> set[str]:
    return set(frame.filter(pl.col("relation") == relation)["station_id"])


def test_the_view_has_the_inside_and_the_boundary_stations_and_nothing_else(snapshot):
    view = build_city_view(CITY, VERSION)
    assert _stations(view.nodes, "inside") == {"A", "B"}
    assert _stations(view.nodes, "boundary") == {"C"}
    assert view.diagnostics["inside_stations"] == 2
    assert view.diagnostics["boundary_stations"] == 1


def test_an_edge_between_two_boundary_stations_belongs_to_the_view_but_an_unreached_one_does_not(
    snapshot,
):
    view = build_city_view(CITY, VERSION)
    pairs = set(zip(view.edges["source_station_id"], view.edges["target_station_id"], strict=True))
    assert pairs == {("A", "B"), ("B", "C"), ("C", "B"), ("B", "A")}
    # C -> D is made by a trip that never enters the city, and D is not a station the city reaches.
    assert ("C", "D") not in pairs
    assert view.edge_weights["edge_key"].is_in(view.edges["edge_key"].implode()).all()
    assert view.edge_geometry["edge_key"].is_in(view.edges["edge_key"].implode()).all()


def test_trips_per_day_counts_the_cities_trips_through_their_service_days(snapshot):
    view = build_city_view(CITY, VERSION)
    per_day = dict(zip(view.trips_per_day["dow"], view.trips_per_day["trips_per_day"], strict=True))
    # T1 and T2 run Monday to Friday; T4 and T5 never enter the city. T3 runs on Sundays.
    assert all(per_day[d] == pytest.approx(2.0) for d in range(1, 6))
    assert per_day[6] == pytest.approx(0.0)
    assert per_day[7] == pytest.approx(1.0)
    assert view.diagnostics["regional_trips"] == 3


def test_hubs_are_inside_stations_only_ranked_by_trips(snapshot):
    view = build_city_view(CITY, VERSION)
    assert set(view.hubs["station_id"]) <= {"A", "B"}
    assert view.hubs["rank"].to_list() == list(range(1, view.hubs.height + 1))
    assert view.hubs["station_id"][0] == "B"  # every trip through the city calls at B


def test_betweenness_is_exact_for_a_city_and_the_view_is_judged_on_its_own_trips(snapshot):
    view = build_city_view(CITY, VERSION)
    assert view.diagnostics["betweenness_pivots"] == view.nodes.height
    assert set(view.suitability) == {
        "network_construction",
        "journey_planning",
        "reliability_analysis",
        "cascading_failure_simulation",
        "realtime_propagation",
    }
    assert view.suitability["network_construction"]["status"] != "unsuitable"


def test_a_city_that_covers_no_station_has_an_empty_view(snapshot):
    nowhere = City("nowhere", "Nowhere", "CH", SRC, BoundingBox(10.0, 10.1, 10.0, 10.1))
    view = build_city_view(nowhere, VERSION)
    assert view.nodes.height == 0
    assert view.edges.height == 0
    assert view.trips_per_day["trips_per_day"].sum() == 0


def test_the_view_is_cached_per_snapshot_and_read_back_equal(snapshot):
    assert read_city_view(CITY, VERSION) is None
    built = city_view(CITY)  # default: the latest graph snapshot
    cached = read_city_view(CITY, VERSION)
    assert cached is not None
    for name, frame in built.frames().items():
        assert cached.frames()[name].equals(frame), name
    assert cached.suitability == built.suitability
    assert cached.diagnostics == built.diagnostics


def test_a_cached_view_of_another_contract_is_rebuilt(snapshot, tmp_path):
    city_view(CITY)
    meta = tmp_path / "silver" / "city" / CITY.id / VERSION / "view.json"
    meta.write_text(meta.read_text().replace('"contract_version": "4"', '"contract_version": "3"'))
    assert read_city_view(CITY, VERSION) is None
    assert city_view(CITY).nodes.height == 3


def test_a_city_of_another_source_is_refused(snapshot):
    other = City("x", "X", "CH", "some-other-feed", CITY.boundary)
    with pytest.raises(Exception, match="some-other-feed"):
        build_city_view(other, VERSION)


def test_a_missing_snapshot_is_reported(snapshot):
    with pytest.raises(CityViewError, match="no snapshot"):
        build_city_view(CITY, "gtfs_fp2026_19990101")


def test_a_view_built_for_another_boundary_is_rebuilt(snapshot):
    city_view(CITY)
    wider = City("testville", "Testville", "CH", SRC, BoundingBox(46.9, 47.5, 7.9, 8.5))
    assert read_city_view(wider, VERSION) is None
    assert city_view(wider).nodes.filter(pl.col("relation") == "inside").height == 4
