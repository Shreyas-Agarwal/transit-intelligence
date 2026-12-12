from __future__ import annotations

import polars as pl

from ingestion.transform.validate import validate_snapshot


def test_good_tables_pass(good_tables):
    report = validate_snapshot("20260805", good_tables)
    assert report.passed, report.failures


def test_missing_required_column_fails(good_tables):
    tables = dict(good_tables)
    tables["stops"] = tables["stops"].drop("stop_lat")

    report = validate_snapshot("20260805", tables)

    assert not report.passed
    assert any(f.table == "stops" and f.check == "required_columns" for f in report.failures)


def test_null_in_required_column_fails(good_tables):
    tables = dict(good_tables)
    stops = tables["stops"].clone()
    stops[0, "stop_name"] = None
    tables["stops"] = stops

    report = validate_snapshot("20260805", tables)

    assert not report.passed
    assert any(f.table == "stops" and f.check == "not_null" for f in report.failures)


def test_row_count_out_of_range_fails(good_tables):
    tables = dict(good_tables)
    tables["routes"] = tables["routes"].head(2)  # far below the 500-row floor

    report = validate_snapshot("20260805", tables)

    assert not report.passed
    assert any(f.table == "routes" and f.check == "row_count_range" for f in report.failures)


def test_orphaned_route_id_fails_referential_integrity(good_tables):
    tables = dict(good_tables)
    trips = tables["trips"].clone()
    trips[0, "route_id"] = "R_DOES_NOT_EXIST"
    tables["trips"] = trips

    report = validate_snapshot("20260805", tables)

    assert not report.passed
    assert any(f.table == "trips" and f.check == "referential_integrity" for f in report.failures)


def test_missing_table_does_not_crash_referential_integrity():
    # No "routes" table at all — referential integrity check should skip, not raise.
    tables = {
        "trips": pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]}),
    }
    report = validate_snapshot("20260805", tables)
    assert not any(f.check == "referential_integrity" for f in report.failures)


def _checks(report, attr="failures"):
    return {(f.table, f.check) for f in getattr(report, attr)}


def test_duplicate_primary_key_fails(good_tables):
    tables = dict(good_tables)
    trips = tables["trips"].clone()
    trips[1, "trip_id"] = trips[0, "trip_id"]
    tables["trips"] = trips
    assert ("trips", "unique_key") in _checks(validate_snapshot("v", tables))


def test_a_few_unparseable_rows_are_tolerated_with_a_warning(good_tables):
    # 1 bad latitude among 20,000 stops (0.005%) is under the quarantine threshold.
    tables = dict(good_tables)
    stops = tables["stops"].with_columns(pl.col("stop_lat").cast(pl.String))
    stops[0, "stop_lat"] = "not-a-number"
    tables["stops"] = stops

    report = validate_snapshot("v", tables)

    assert report.passed, report.failures
    assert ("stops", "quarantined_rows") in _checks(report, "warnings")


def test_too_many_unparseable_rows_reject_the_snapshot(good_tables):
    tables = dict(good_tables)
    stops = tables["stops"].with_columns(
        pl.when(pl.int_range(pl.len()) % 10 == 0)
        .then(pl.lit("bad"))
        .otherwise(pl.col("stop_lat").cast(pl.String))
        .alias("stop_lat")
    )
    tables["stops"] = stops
    assert ("stops", "type_parse") in _checks(validate_snapshot("v", tables))


def test_unparseable_optional_value_is_a_warning_not_a_failure(good_tables):
    tables = dict(good_tables)
    st = tables["stop_times"].with_columns(pl.lit("07:00:00").alias("arrival_time"))
    st[0, "arrival_time"] = "soon"
    tables["stop_times"] = st
    report = validate_snapshot("v", tables)
    assert report.passed
    assert ("stop_times", "unparseable_value") in _checks(report, "warnings")


def test_dangling_transfer_and_frequency_references_warn_but_never_reject(
    good_tables, optional_tables
):
    tables = {**good_tables, **optional_tables}
    tables["transfers"] = pl.DataFrame(
        {"from_stop_id": ["S0", "GHOST"], "to_stop_id": ["S20", "S0"]}
    )
    freq = tables["frequencies"].clone()
    freq[0, "trip_id"] = "NO_SUCH_TRIP"
    tables["frequencies"] = freq

    report = validate_snapshot("v", tables)

    assert report.passed, report.failures
    warned = _checks(report, "warnings")
    assert ("transfers", "dangling_reference") in warned
    assert ("frequencies", "dangling_reference") in warned


def test_service_without_calendar_information_warns(good_tables, optional_tables):
    tables = {**good_tables, **optional_tables}
    trips = tables["trips"].clone()
    trips[0, "service_id"] = "UNSCHEDULED"
    tables["trips"] = trips
    report = validate_snapshot("v", tables)
    assert report.passed
    assert ("trips", "service_without_calendar") in _checks(report, "warnings")


def test_optional_table_present_but_missing_its_required_columns_fails(good_tables):
    tables = {**good_tables, "calendar": pl.DataFrame({"service_id": ["S"]})}
    assert ("calendar", "required_columns") in _checks(validate_snapshot("v", tables))
