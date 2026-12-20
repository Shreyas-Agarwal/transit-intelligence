from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.access_temporal import (
    FLOOR,
    cantons_table,
    grid_frame,
    last_departures,
    stations_table,
    summary,
)

VERSION = "snap"
DAYS = {
    "weekday": dt.date(2027, 1, 19),
    "saturday": dt.date(2027, 1, 23),
    "sunday": dt.date(2027, 1, 24),
}
TIMES = ("06:00", "12:00", "21:00", "23:00")


def test_last_departure_ignores_arrivals_and_the_neighbouring_days(tmp_path: Path) -> None:
    # Route 1 runs stations 0, 1, 2. The own trip leaves 0 at 23:00, 1 at 23:30 and ends at 2 at
    # 24:10. The previous day's late trip (shift -1) and the next day's early trip (+1) are not its.
    pl.DataFrame(
        {
            "route_key": [1, 1, 1],
            "day_shift": pl.Series([0, -1, 1], dtype=pl.Int8),
            "departure_secs": [
                [82_800, 84_600, 87_000],
                [86_000, 88_000, 89_000],
                [90_000, 91_000, 92_000],
            ],
        }
    ).write_parquet(tmp_path / "trips.parquet")
    pl.DataFrame({"route_key": [1, 1, 1], "position": [0, 1, 2], "station_idx": [0, 1, 2]}).cast(
        {"position": pl.Int32, "station_idx": pl.UInt32}
    ).write_parquet(tmp_path / "routes.parquet")
    got = last_departures(tmp_path).sort("station_idx")
    # The last stop (station 2) is only an arrival.
    assert got["station_idx"].to_list() == [0, 1]
    assert got["last_departure"].to_list() == [82_800, 84_600]


def write_cell(root: Path, date: dt.date, time: str, r60: list[float]) -> None:
    folder = root / VERSION / "reachability" / date.isoformat() / time.replace(":", "")
    folder.mkdir(parents=True)
    pl.DataFrame(
        {
            "station_idx": [0, 1, 2],
            "station_name": ["A", "B", "Abroad"],
            "lat": [47.0, 46.5, 48.0],
            "lon": [8.0, 7.0, 2.0],
            "canton": ["ZH", "BE", None],
            "in_switzerland": [True, True, False],
            "r30": [0.0] * 3,
            "r60": r60,
            "r90": [0.0] * 3,
        }
    ).write_parquet(folder / "stations.parquet")


@pytest.fixture
def grid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> pl.DataFrame:
    root = tmp_path / "access"
    monkeypatch.setenv("GTFS_S_SILVER_ACCESS_DIR", str(root))
    values = {
        # ZH keeps most of its reach in the evening, BE loses most of it; Sunday halves both
        ("weekday", "06:00"): [20.0, 20.0, 0.0],
        ("weekday", "12:00"): [100.0, 40.0, 5.0],
        ("weekday", "21:00"): [90.0, 10.0, 5.0],
        ("weekday", "23:00"): [30.0, 2.0, 0.0],
        ("sunday", "06:00"): [5.0, 5.0, 0.0],
        ("sunday", "12:00"): [50.0, 20.0, 1.0],
        ("sunday", "21:00"): [40.0, 4.0, 1.0],
        ("sunday", "23:00"): [8.0, 0.0, 0.0],
    }
    # Saturday is the weekday's twin
    values |= {("saturday", time): r60 for (day, time), r60 in values.items() if day == "weekday"}
    for (day, time), r60 in values.items():
        write_cell(root, DAYS[day], time, r60)
    return grid_frame(VERSION, DAYS, TIMES)


def departures(value: int) -> pl.DataFrame:
    return (
        pl.DataFrame({"station_idx": [0, 1]})
        .with_columns(pl.lit(value).alias("last_departure"), pl.lit(value).alias("latest_useful"))
        .cast({"station_idx": pl.UInt32})
    )


def test_the_grid_has_a_row_for_each_station_day_and_time(grid: pl.DataFrame) -> None:
    assert grid.height == 3 * 3 * 4
    assert set(grid["day"]) == {"weekday", "saturday", "sunday"}


def test_ratios_and_quiet_stations(grid: pl.DataFrame) -> None:
    last = {d: departures(86_000).select("station_idx", "last_departure") for d in DAYS}
    useful = {d: departures(80_000).select("station_idx", "latest_useful") for d in DAYS}
    table = stations_table(VERSION, DAYS, TIMES, grid, last, useful)
    # Only the stations in Switzerland are listed.
    assert table["station_name"].to_list() == ["A", "B"]
    a, b = table.to_dicts()
    assert a["evening_ratio"] == pytest.approx(0.9)
    assert b["evening_ratio"] == pytest.approx(0.25)
    assert a["sunday_ratio"] == pytest.approx(0.5)
    # 30 places at 23:00 is above the floor, 2 is under it
    assert (a["quiet_after_22_weekday"], b["quiet_after_22_weekday"]) == (False, True)
    assert a["quiet_after_22_sunday"] is True
    assert a["r60_weekday_2300"] == 30.0
    assert a["last_departure_weekday"] == 86_000
    assert a["latest_useful_sunday"] == 80_000


def test_a_ratio_needs_service_to_start_from(grid: pl.DataFrame) -> None:
    # B reaches fewer than the floor at 12:00 on Sunday's stand-in: no ratio from nothing
    low = grid.with_columns(
        pl.when((pl.col("station_idx") == 1) & (pl.col("time") == "12:00"))
        .then(FLOOR - 1)
        .otherwise(pl.col("r60"))
        .alias("r60")
    )
    last = {d: departures(0).select("station_idx", "last_departure") for d in DAYS}
    useful = {d: departures(0).select("station_idx", "latest_useful") for d in DAYS}
    table = stations_table(VERSION, DAYS, TIMES, low, last, useful)
    assert table.filter(pl.col("station_idx") == 1)["evening_ratio"].to_list() == [None]


def test_cantons_and_the_summary_name_the_biggest_evening_loss(grid: pl.DataFrame) -> None:
    last = {d: departures(86_000).select("station_idx", "last_departure") for d in DAYS}
    useful = {d: departures(80_000).select("station_idx", "latest_useful") for d in DAYS}
    stations = stations_table(VERSION, DAYS, TIMES, grid, last, useful)
    cantons = cantons_table(stations, grid)
    assert set(cantons["canton"]) == {"CH", "BE", "ZH"}
    be = cantons.filter((pl.col("canton") == "BE") & (pl.col("day") == "weekday"))
    assert be.filter(pl.col("time") == "21:00")["median_r60"].to_list() == [10.0]
    assert be.filter(pl.col("time") == "23:00")["share_under_floor"].to_list() == [1.0]
    found = summary(stations, cantons, DAYS)
    loss = found["evening_loss_largest"]
    assert isinstance(loss, list)
    assert loss[0]["canton"] == "BE"
