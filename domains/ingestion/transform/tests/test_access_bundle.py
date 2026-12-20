from __future__ import annotations

import datetime as dt
import json

import polars as pl
import pytest

import ingestion.transform.validate as validate_module
from ingestion.transform.access_bundle import build_bundle
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot

from .conftest import write_snapshot

VERSION = "gtfs_fp2026_20260805"
TUESDAY = dt.date(2026, 8, 4)

STOPS = {"A": (47.00, 8.00), "B": (47.05, 8.05), "C": (47.10, 8.10), "D": (48.86, 2.35)}  # D: Paris
# trip: (route, service, [(stop, arrival, departure)])
TRIPS = {
    # runs every weekday: in Tuesday's timetable as it is
    "DAY": (
        "R1",
        "WEEK",
        [
            ("A", "08:00:00", "08:00:00"),
            ("B", "08:30:00", "08:31:00"),
            ("C", "09:00:00", "09:00:00"),
        ],
    ),
    # runs on Monday and ends after midnight: Tuesday's timetable holds its tail, 24 h earlier
    "NIGHT": (
        "R1",
        "MON",
        [
            ("A", "23:30:00", "23:30:00"),
            ("B", "24:20:00", "24:21:00"),
            ("C", "25:10:00", "25:10:00"),
        ],
    ),
    # Monday, over before midnight: not in Tuesday's timetable
    "MONDAY": (
        "R1",
        "MON",
        [
            ("A", "20:00:00", "20:00:00"),
            ("B", "20:30:00", "20:31:00"),
            ("C", "21:00:00", "21:00:00"),
        ],
    ),
    # Wednesday, leaves early: Tuesday's late-evening searches can ride it, 24 h later
    "EARLY": (
        "R1",
        "WED",
        [
            ("A", "05:00:00", "05:00:00"),
            ("B", "05:30:00", "05:31:00"),
            ("C", "06:00:00", "06:00:00"),
        ],
    ),
    # A lift: one template run, repeated every 2 minutes from 10:00 up to (not including) 10:10
    "LIFT": ("R1", "WEEK", [("A", "10:00:00", "10:00:00"), ("B", "10:05:00", "10:05:00")]),
    # A trip abroad: its far end is a station but not a destination
    "ABROAD": ("R1", "WEEK", [("A", "14:00:00", "14:00:00"), ("D", "20:00:00", "20:00:00")]),
    # Wednesday at midday: too late to matter
    "NOON": (
        "R1",
        "WED",
        [
            ("A", "12:00:00", "12:00:00"),
            ("B", "12:30:00", "12:31:00"),
            ("C", "13:00:00", "13:00:00"),
        ],
    ),
}


def _secs(clock: str) -> int:
    h, m, s = (int(x) for x in clock.split(":"))
    return h * 3600 + m * 60 + s


def _tables() -> dict[str, pl.DataFrame]:
    events = [
        (trip, stop, i + 1, arr, dep)
        for trip, (_, _, calls) in TRIPS.items()
        for i, (stop, arr, dep) in enumerate(calls)
    ]
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

    def calendar(service: str, on: set[str]) -> dict[str, str]:
        return {
            "service_id": service,
            **{d: "1" if d in on else "0" for d in days},
            "start_date": "20260803",
            "end_date": "20260816",
        }

    return {
        "stops": pl.DataFrame(
            {
                "stop_id": list(STOPS),
                "stop_name": list(STOPS),
                "stop_lat": [v[0] for v in STOPS.values()],
                "stop_lon": [v[1] for v in STOPS.values()],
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
                "departure_time": [e[4] for e in events],
            }
        ),
        "frequencies": pl.DataFrame(
            {
                "trip_id": ["LIFT"],
                "start_time": ["10:00:00"],
                "end_time": ["10:10:00"],
                "headway_secs": ["120"],
                "exact_times": ["1"],
            }
        ),
        "calendar": pl.DataFrame(
            [
                calendar("WEEK", {"monday", "tuesday", "wednesday", "thursday", "friday"}),
                calendar("MON", {"monday"}),
                calendar("WED", {"wednesday"}),
            ]
        ),
    }


@pytest.fixture
def bundle(bronze_root, silver_root, graph_root, tmp_path, monkeypatch):
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    monkeypatch.setenv("GTFS_S_SILVER_DIAGNOSTICS_DIR", str(tmp_path / "silver" / "diagnostics"))
    monkeypatch.setenv("GTFS_S_SILVER_ACCESS_DIR", str(tmp_path / "silver" / "access"))
    path = write_snapshot(bronze_root, VERSION, _tables())
    result = transform_snapshot(Snapshot(version=VERSION, path=path))
    assert result.graph_path is not None
    return build_bundle(VERSION, TUESDAY)


def _trips(folder) -> dict[str, tuple[list[int], list[int]]]:
    frame = pl.read_parquet(folder / "trips.parquet").filter(
        ~pl.col("trip_id").is_in(["LIFT", "ABROAD"])
    )
    return {
        row["trip_id"]: (row["arrival_secs"], row["departure_secs"])
        for row in frame.iter_rows(named=True)
    }


def test_the_date_holds_its_own_trips_the_tail_of_last_nights_and_the_early_ones_of_tomorrow(
    bundle,
):
    assert set(_trips(bundle)) == {"DAY", "NIGHT", "EARLY"}


def test_the_trips_of_the_date_keep_their_times(bundle):
    arrivals, departures = _trips(bundle)["DAY"]
    assert arrivals == [_secs("08:00:00"), _secs("08:30:00"), _secs("09:00:00")]
    assert departures == [_secs("08:00:00"), _secs("08:31:00"), _secs("09:00:00")]


def test_last_nights_trip_is_shifted_back_a_day_and_runs_into_the_small_hours(bundle):
    arrivals, departures = _trips(bundle)["NIGHT"]
    assert arrivals == [
        _secs("23:30:00") - 86400,
        _secs("24:20:00") - 86400,
        _secs("25:10:00") - 86400,
    ]
    assert departures[1] == _secs("24:21:00") - 86400
    assert arrivals[1] > 0, "the tail of the trip is after 00:00 of the date"


def test_tomorrows_early_trip_is_shifted_forward_a_day(bundle):
    arrivals, _ = _trips(bundle)["EARLY"]
    assert arrivals == [
        _secs("05:00:00") + 86400,
        _secs("05:30:00") + 86400,
        _secs("06:00:00") + 86400,
    ]


def test_each_trip_says_which_date_it_belongs_to(bundle):
    frame = pl.read_parquet(bundle / "trips.parquet")
    shift = dict(zip(frame["trip_id"], frame["day_shift"], strict=True))
    assert shift["DAY"] == 0
    assert shift["NIGHT"] == -1
    assert shift["EARLY"] == 1
    assert frame.schema["day_shift"] == pl.Int8


def test_stations_routes_and_transfers_are_flat_and_indexed(bundle):
    stations = pl.read_parquet(bundle / "stations.parquet")
    assert stations["station_idx"].to_list() == list(range(stations.height))
    assert stations["station_id"].to_list() == sorted(stations["station_id"].to_list())
    routes = pl.read_parquet(bundle / "routes.parquet")
    assert max(routes["station_idx"].to_list()) < stations.height
    assert sorted(routes.group_by("route_key").len()["len"].to_list()) == [2, 2, 3]
    meta = json.loads((bundle / "meta.json").read_text())
    assert meta["date"] == "2026-08-04"
    assert meta["trips"] == 9
    assert "rail" in meta["modes"]
    assert set(pl.read_parquet(bundle / "trips.parquet")["mode"].unique()) <= set(
        range(len(meta["modes"]))
    )


def test_a_frequency_template_runs_at_every_headway_until_the_end_time(bundle):
    lift = pl.read_parquet(bundle / "trips.parquet").filter(pl.col("trip_id") == "LIFT")
    departures = sorted(d[0] for d in lift["departure_secs"])
    assert departures == [_secs("10:00:00") + 120 * k for k in range(5)]
    # Each run keeps the template's ride time of five minutes.
    assert {
        a[1] - d[0] for a, d in zip(lift["arrival_secs"], lift["departure_secs"], strict=True)
    } == {300}


def test_only_places_in_switzerland_count_as_destinations(bundle):
    stations = pl.read_parquet(bundle / "stations.parquet")
    flags = dict(zip(stations["station_id"], stations["dest"], strict=True))
    assert flags["D"] is False, "Paris is not a destination"
    assert flags["A"] and flags["B"] and flags["C"]
