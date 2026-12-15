from __future__ import annotations

import datetime as dt

import polars as pl

from ingestion.transform.service_calendar import build_service_days, weekday_date_counts

D = dt.date


def _calendar(service_id="S", start=None, end=None, days="1111100") -> pl.LazyFrame:
    start, end = start or D(2026, 8, 3), end or D(2026, 8, 16)
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    return pl.LazyFrame(
        {
            "service_id": [service_id],
            **{n: [d == "1"] for n, d in zip(names, days, strict=True)},
            "start_date": [start],
            "end_date": [end],
        }
    )


def _dates(df: pl.DataFrame | None, service="S") -> list[dt.date]:
    assert df is not None
    return df.filter(pl.col("service_id") == service)["date"].to_list()


def test_weekly_pattern_expands_over_the_date_range():
    days = build_service_days(_calendar(), None)
    got = _dates(days)
    assert len(got) == 10  # two Mon-Fri weeks
    assert D(2026, 8, 3) in got and D(2026, 8, 8) not in got  # Mon yes, Sat no


def test_exception_type_2_removes_and_type_1_adds():
    exceptions = pl.LazyFrame(
        {
            "service_id": ["S", "S"],
            "date": [D(2026, 8, 4), D(2026, 8, 8)],  # remove a Tuesday, add a Saturday
            "exception_type": [2, 1],
        }
    )
    got = _dates(build_service_days(_calendar(), exceptions))
    assert D(2026, 8, 4) not in got
    assert D(2026, 8, 8) in got
    assert len(got) == 10


def test_service_defined_only_by_calendar_dates_is_supported():
    exceptions = pl.LazyFrame(
        {"service_id": ["ONLY"], "date": [D(2026, 12, 25)], "exception_type": [1]}
    )
    assert _dates(build_service_days(None, exceptions), "ONLY") == [D(2026, 12, 25)]


def test_unused_services_are_not_expanded():
    only = pl.DataFrame({"service_id": ["KEEP"]})
    cal = pl.concat([_calendar("KEEP"), _calendar("DROP")])
    days = build_service_days(cal, None, only)
    assert days is not None and set(days["service_id"]) == {"KEEP"}


def test_inverted_date_range_yields_no_days_instead_of_failing():
    days = build_service_days(_calendar(start=D(2026, 9, 1), end=D(2026, 8, 1)), None)
    assert days is not None and days.is_empty()


def test_no_calendar_information_returns_none():
    assert build_service_days(None, None) is None


def test_weekday_counts_are_the_weight_denominators():
    days = build_service_days(_calendar(), None)
    assert days is not None
    per_service, per_weekday = weekday_date_counts(days)
    assert per_service.filter(pl.col("dow") == 1)["n_dates"].to_list() == [2]  # 2 Mondays
    assert per_weekday.filter(pl.col("dow") == 6).is_empty()  # no Saturdays at all
    assert per_weekday.filter(pl.col("dow") == 1)["n_total"].to_list() == [2]


def test_service_days_written_in_parts_equal_the_whole(tmp_path):
    import datetime as dt

    from ingestion.transform import national

    monkey = national.SERVICE_DAYS_PARTS
    national.SERVICE_DAYS_PARTS = 3
    try:
        calendar = pl.DataFrame(
            {
                "service_id": [f"s{i}" for i in range(7)],
                "monday": ["1"] * 7,
                **{
                    d: ["0"] * 7
                    for d in ("tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
                },
                "start_date": ["20261207"] * 7,
                "end_date": ["20261221"] * 7,
            }
        )
        exceptions = pl.DataFrame(
            {
                "service_id": ["s1", "s8"],
                "date": ["20261214", "20261215"],
                "exception_type": ["2", "1"],
            }
        )
        rows = national.write_service_days(
            {"calendar": calendar, "calendar_dates": exceptions}, tmp_path
        )
    finally:
        national.SERVICE_DAYS_PARTS = monkey
    parts = sorted((tmp_path / "service_days").glob("part=*.parquet"))
    assert len(parts) == 3
    got = pl.concat([pl.read_parquet(p) for p in parts])
    assert rows == got.height
    assert got["service_id"].n_unique() == 8  # s0..s6 plus s8, only in the exceptions
    assert got.filter(pl.col("service_id") == "s1")["date"].to_list() == [
        dt.date(2026, 12, 7),
        dt.date(2026, 12, 21),
    ]
    assert got.is_duplicated().sum() == 0
