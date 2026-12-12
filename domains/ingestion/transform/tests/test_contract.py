from __future__ import annotations

import datetime as dt

import polars as pl

from ingestion.transform.contract import analyze, apply_contract, quarantined, typed


def _stop_times(**cols: list[str | None]) -> pl.LazyFrame:
    n = len(next(iter(cols.values())))
    base: dict[str, list[str | None]] = {
        "trip_id": ["T"] * n,
        "stop_id": ["S"] * n,
        "stop_sequence": [str(i) for i in range(n)],
    }
    return pl.LazyFrame({**base, **cols})


def test_gtfs_times_past_midnight_become_seconds_not_clock_times():
    lf = _stop_times(
        arrival_time=["05:32:00", "24:00:00", "25:10:30", "5:03:00"],
        departure_time=["05:32:00", "24:00:00", "25:10:30", "5:03:00"],
    )
    out = typed("stop_times", lf).collect()
    assert out["arrival_secs"].to_list() == [19920, 86400, 90630, 18180]
    assert out.schema["arrival_secs"] == pl.Int32
    assert "arrival_time" not in out.columns  # renamed: seconds must not look like a time


def test_blank_and_whitespace_values_are_null_not_errors():
    lf = _stop_times(arrival_time=["", "  ", "07:00:00"], departure_time=[None, "", "07:00:00"])
    out = typed("stop_times", lf).collect()
    assert out["arrival_secs"].to_list() == [None, None, 25200]
    report = analyze("stop_times", lf)
    assert report is not None and report.quarantined_rows == 0 and not report.nulled_values


def test_unparseable_optional_value_becomes_null_and_is_counted():
    lf = _stop_times(arrival_time=["07:00:00", "garbage", "07:61:00"], departure_time=["x"] * 3)
    out = typed("stop_times", lf).collect()
    assert out["arrival_secs"].to_list() == [25200, None, None]
    report = analyze("stop_times", lf)
    assert report is not None
    assert report.quarantined_rows == 0
    assert report.nulled_values == {"arrival_time": 2, "departure_time": 3}


def test_unparseable_required_value_quarantines_the_row():
    lf = _stop_times(arrival_time=["07:00:00"] * 3)
    lf = lf.with_columns(pl.Series("stop_sequence", ["1", "oops", "3"]))
    out = typed("stop_times", lf).collect()
    assert out["stop_sequence"].to_list() == [1, 3]
    report = analyze("stop_times", lf)
    assert report is not None and report.quarantined_rows == 1
    held = quarantined("stop_times", lf)
    assert held["stop_sequence"].to_list() == ["oops"]  # raw, for inspection


def test_stops_coordinates_and_location_type_default():
    lf = pl.LazyFrame(
        {
            "stop_id": ["A", "B"],
            "stop_lat": ["47.3769", "46.9"],
            "stop_lon": ["8.5417", "7.4"],
            "location_type": [None, "1"],
        }
    )
    out = typed("stops", lf).collect()
    assert out.schema["stop_lat"] == pl.Float64
    assert out["location_type"].to_list() == [0, 1]  # GTFS default 0


def test_calendar_flags_and_dates():
    lf = pl.LazyFrame(
        {
            "service_id": ["S"],
            "monday": ["1"], "tuesday": ["0"], "wednesday": ["1"], "thursday": ["1"],
            "friday": ["1"], "saturday": ["0"], "sunday": ["0"],
            "start_date": ["20261214"],
            "end_date": ["20271212"],
        }
    )  # fmt: skip
    row = typed("calendar", lf).collect().row(0, named=True)
    assert row["monday"] is True and row["tuesday"] is False
    assert row["start_date"] == dt.date(2026, 12, 14)


def test_unknown_columns_and_tables_pass_through():
    lf = pl.LazyFrame({"stop_id": ["A"], "stop_lat": ["1"], "stop_lon": ["2"], "hints": ["x"]})
    assert typed("stops", lf).collect()["hints"].to_list() == ["x"]
    other = pl.LazyFrame({"anything": ["1"]})
    assert apply_contract({"made_up_table": other})["made_up_table"].collect()["anything"][0] == "1"


def test_applying_the_contract_twice_is_a_no_op():
    lf = _stop_times(arrival_time=["25:00:00"], departure_time=["25:00:00"])
    once = typed("stop_times", lf)
    assert once.collect().equals(typed("stop_times", once).collect())
