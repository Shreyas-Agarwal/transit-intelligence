from __future__ import annotations

from pathlib import Path

import polars as pl

from ingestion.transform.cascade_experiments import (
    by_duration,
    by_hour,
    by_position,
    by_station,
    rankings,
)
from ingestion.transform.cascade_sweep import load_peak, sweep
from tests.test_cascade_sweep import BOX, DAY, _silver


def _runs(*rows: tuple[int, int, str, str, float, int]) -> pl.DataFrame:
    """`(hour, delay_s, line, station, position, trips_hit)` per case."""
    return pl.DataFrame(
        [
            {
                "hour": hour,
                "delay_s": delay_s,
                "line": line,
                "headsign": "end",
                "mode": "tram",
                "station_id": station,
                "position": position,
                "trips_hit": hit,
                "passed_on_s": hit * 60,
                "unfinished": False,
            }
            for hour, delay_s, line, station, position, hit in rows
        ]
    )


def test_hours_are_also_compared_on_the_holds_they_share():
    runs = _runs(
        (7, 300, "2", "A", 0.0, 4),
        (7, 300, "2", "A", 0.0, 2),
        (7, 300, "9", "A", 0.0, 9),
        (11, 300, "2", "A", 0.0, 1),
    )

    seven, eleven = by_hour(runs)

    assert seven["trips_hit"] == 5
    # Line 9 does not run at 11, and two trips of line 2 count as one hold.
    assert (seven["same_holds"], seven["same_trips_hit"]) == (1, 3)
    assert eleven["same_trips_hit"] == 1


def test_early_and_late_holds_are_compared_at_the_same_station():
    runs = _runs(
        *[(7, 300, "2", "A", 0.1, 4)] * 10,
        *[(7, 300, "2", "A", 0.9, 1)] * 10,
        # A station with only early holds says nothing about the difference.
        *[(7, 300, "2", "B", 0.1, 20)] * 10,
    )

    found = by_position(runs)

    assert found["same_station"] == [
        {"mode": "tram", "stations": 1, "start_trips_hit": 4.0, "end_trips_hit": 1.0}
    ]


def test_each_further_minute_of_delay_is_set_against_what_it_adds():
    runs = _runs(
        (7, 300, "2", "A", 0.0, 1),
        (7, 600, "2", "A", 0.0, 12),
        # Without a long delay this hour is not part of the comparison.
        (8, 300, "2", "A", 0.0, 1),
    )

    five, ten = by_duration(runs)

    assert five["further_passed_on_per_minute"] is None
    assert ten["passed_on_per_minute_held"] == 1.2
    assert ten["further_passed_on_per_minute"] == 11 / 5


def test_a_station_is_a_source_and_a_sink(tmp_path: Path):
    peak = load_peak(_silver(tmp_path), DAY, 7, boundary=BOX)
    runs, stations = sweep(peak, [300])
    runs = runs.with_columns(hour=pl.lit(7))
    stations = stations.with_columns(hour=pl.lit(7))

    places = by_station(runs, stations).with_columns(station_name=pl.col("station_id"))

    a, b = places.sort("station_id").to_dicts()
    assert (a["station_id"], b["station_id"]) == ("A", "B")
    assert a["departures"] == 2
    assert a["source_passed_on_min"] > 0
    assert b["sink_late_min"] > 0
    assert b["sink_late_min_per_departure"] == b["sink_late_min"] / b["departures"]
    assert rankings(places, 7) == {
        "source_passed_on_min": [],
        "sink_late_min": [],
        "sink_late_min_per_departure": [],
    }


def test_positions_run_from_the_first_stop_to_the_last(tmp_path: Path):
    peak = load_peak(_silver(tmp_path), DAY, 7, boundary=BOX)

    of_first = [
        peak.position[i]
        for i in range(len(peak.timetable))
        if peak.trip_id[peak.timetable.trip[i]] == "first"
    ]

    assert of_first == [0.0, 0.5, 1.0]
