from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.cascade_sweep import areas, load_peak, run_one, sweep
from ingestion.transform.city import get_city

# The box of v1.0.0, around the stops the fixtures put in Zürich.
BOX = get_city("zurich-v1").boundary

DAY = dt.date(2026, 12, 16)
SEVEN = 7 * 3600


def _silver(root: Path) -> Path:
    """Two trams over A-B-C a few minutes apart, and a bus that shares platform B.
    Stop `x` is outside the Zurich box. The bus block runs a second trip back."""
    tables = {
        "stops": {
            "stop_id": ["a", "b", "c", "x"],
            "station_id": ["A", "B", "C", "X"],
            "stop_lat": [47.37, 47.38, 47.39, 47.0],
            "stop_lon": [8.54, 8.55, 8.56, 8.0],
        },
        "routes": {
            "route_id": ["t2", "t3", "b1"],
            "mode": ["tram", "tram", "bus"],
            "line_key": ["2", "3", "1"],
            "route_short_name": ["2", "3", "1"],
        },
        "service_days": {"service_id": ["s"], "date": [DAY]},
        "trips": {
            "trip_id": ["first", "second", "out", "back"],
            "route_id": ["t2", "t3", "b1", "b1"],
            "service_id": ["s"] * 4,
            "block_id": [None, None, "v", "v"],
            "trip_headsign": ["C", "C", "B", "X"],
        },
    }
    stop_times = [
        ("first", "a", 0),
        ("first", "b", 120),
        ("first", "c", 240),
        ("second", "a", 180),
        ("second", "b", 300),
        ("second", "c", 420),
        ("out", "x", 0),
        ("out", "b", 600),
        ("back", "b", 900),
        ("back", "x", 1200),
    ]
    tables["stop_times"] = {
        "trip_id": [trip for trip, _, _ in stop_times],
        "stop_id": [stop for _, stop, _ in stop_times],
        "stop_sequence": list(range(len(stop_times))),
        "arrival_secs": [SEVEN + at for _, _, at in stop_times],
        "departure_secs": [SEVEN + at for _, _, at in stop_times],
    }
    for name, columns in tables.items():
        if name in ("stop_times", "service_days"):
            (root / name).mkdir()
            part = "bucket" if name == "stop_times" else "part"
            pl.DataFrame(columns).write_parquet(root / name / f"{part}=00.parquet")
        else:
            pl.DataFrame(columns).write_parquet(root / f"{name}.parquet")
    return root


def test_the_peak_is_read_with_its_lanes_blocks_and_holdable_stops(tmp_path: Path):
    peak = load_peak(_silver(tmp_path), DAY, 7, boundary=BOX)
    table = peak.timetable

    by_trip = dict(zip(peak.trip_id, peak.mode, strict=True))
    assert by_trip == {"back": "bus", "first": "tram", "out": "bus", "second": "tram"}
    # Both trams, whatever their line, keep their order from A to B and from B to C.
    assert sum(leader >= 0 for leader in table.ahead) == 2
    assert len(table.successor) == 1
    # Not at the end of a trip, and not outside the region.
    held = sorted((peak.trip_id[table.trip[i]], peak.station[i]) for i in peak.holdable)
    assert held == [("back", "B"), ("first", "A"), ("first", "B"), ("second", "A"), ("second", "B")]


def test_platform_capacity_is_that_of_the_whole_day(tmp_path: Path):
    silver = _silver(tmp_path)
    # Two buses stand at B together in the evening, far outside the hours read.
    evening = pl.DataFrame(
        {
            "trip_id": ["late1", "late2"],
            "stop_id": ["b", "b"],
            "stop_sequence": [0, 0],
            "arrival_secs": [20 * 3600] * 2,
            "departure_secs": [20 * 3600] * 2,
        }
    )
    trips = pl.read_parquet(silver / "trips.parquet")
    extra = trips.filter(pl.col("trip_id") == "out").with_columns(
        trip_id=pl.lit("late1"), block_id=pl.lit(None, pl.String)
    )
    pl.concat([trips, extra, extra.with_columns(trip_id=pl.lit("late2"))]).write_parquet(
        silver / "trips.parquet"
    )
    bucket = silver / "stop_times" / "bucket=00.parquet"
    pl.concat([pl.read_parquet(bucket), evening]).write_parquet(bucket)

    peak = load_peak(silver, DAY, 7, boundary=BOX)

    at_b = next(i for i, station in enumerate(peak.station) if station == "B")
    assert peak.timetable.capacity[peak.timetable.platform[at_b]] == 2


def test_a_held_tram_holds_up_the_one_behind(tmp_path: Path):
    peak = load_peak(_silver(tmp_path), DAY, 7, boundary=BOX)
    first_at_a = next(
        i
        for i in peak.holdable
        if peak.trip_id[peak.timetable.trip[i]] == "first" and peak.station[i] == "A"
    )

    row, stations = run_one(peak, first_at_a, 480)

    # The second tram, and the bus due at B just as the late tram gets there.
    assert row["trips_hit"] == 2
    # 330 s outside A while the first is held there, then 60 s for the bus at B
    # and 60 s for the second tram behind it.
    assert row["platform_wait_s"] == 450
    assert row["own_delay_at_end_s"] == 480
    assert int(str(row["queued_s"])) > 0
    # Held at A too: it follows the first tram out of there to B.
    assert stations["B"][0] > 0


def test_a_sweep_covers_every_stop_and_delay_alike_on_several_workers(tmp_path: Path):
    peak = load_peak(_silver(tmp_path), DAY, 7, boundary=BOX)

    runs, stations = sweep(peak, [180, 480])
    again = sweep(peak, [180, 480], workers=2)

    assert runs.height == 2 * len(peak.holdable)
    assert runs.equals(again[0])
    assert stations.equals(again[1])


def test_areas_do_not_chain():
    # Three stations in a row, each 400 m from the next.
    stations = pl.DataFrame(
        {
            "delay_s": [300] * 3,
            "station_name": ["a", "b", "c"],
            "station_id": ["a", "b", "c"],
            "geographic_scope": ["inside"] * 3,
            "station_lat": [47.3700, 47.3736, 47.3772],
            "station_lon": [8.54] * 3,
            "lateness_s": [30.0, 20.0, 10.0],
        }
    )

    found = areas(stations, 300)

    assert [(area["around"], area["stations"]) for area in found] == [("a", 2), ("c", 1)]


def test_a_day_without_trips_is_refused(tmp_path: Path):
    with pytest.raises(ValueError, match="no trips"):
        load_peak(_silver(tmp_path), dt.date(2030, 1, 1), 7, boundary=BOX)
