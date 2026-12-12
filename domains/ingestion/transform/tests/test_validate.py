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
    assert "stops.stop_lat.missing_column" in _checks(report)


def test_a_single_blank_stop_name_is_tolerated_and_reported(good_tables):
    tables = dict(good_tables)
    stops = tables["stops"].clone()
    stops[0, "stop_name"] = None
    tables["stops"] = stops

    report = validate_snapshot("20260805", tables)

    assert report.passed, report.failures
    assert "stops.stop_name.missing" in _checks(report, "warnings")


def test_row_count_out_of_range_fails(good_tables):
    tables = dict(good_tables)
    tables["routes"] = tables["routes"].head(2)  # far below the 500-row floor

    report = validate_snapshot("20260805", tables)

    assert not report.passed
    assert "routes.rows.out_of_range" in _checks(report)


def test_one_orphaned_route_id_is_marked_not_rejected(good_tables):
    tables = dict(good_tables)
    trips = tables["trips"].clone()
    trips[0, "route_id"] = "R_DOES_NOT_EXIST"
    tables["trips"] = trips

    report = validate_snapshot("20260805", tables)

    assert report.passed, report.failures
    assert "trips.route_id.unresolved" in _checks(report, "warnings")


def test_many_orphaned_route_ids_reject_the_snapshot(good_tables):
    tables = dict(good_tables)
    tables["trips"] = tables["trips"].with_columns(
        pl.when(pl.int_range(pl.len()) % 100 == 0)
        .then(pl.lit("R_DOES_NOT_EXIST"))
        .otherwise("route_id")
        .alias("route_id")
    )
    assert "trips.route_id.unresolved" in _checks(validate_snapshot("v", tables))


def test_missing_required_table_is_rejected_without_crashing():
    tables = {
        "trips": pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]}),
    }
    report = validate_snapshot("20260805", tables)
    assert "stops.table.missing" in _checks(report)


def _checks(report, attr="failures"):
    return {c.check_id for c in getattr(report, attr)}


def test_conflicting_duplicate_primary_key_fails(good_tables):
    tables = dict(good_tables)
    trips = tables["trips"].clone()
    trips[1, "trip_id"] = trips[0, "trip_id"]
    tables["trips"] = trips
    assert "trips.trip_id.conflicting_duplicate" in _checks(validate_snapshot("v", tables))


def test_identical_duplicate_rows_are_deduplicated(good_tables):
    tables = {
        **good_tables,
        "routes": pl.concat([good_tables["routes"], good_tables["routes"][:1]]),
    }
    report = validate_snapshot("v", tables)
    assert report.passed, report.failures
    assert report.conformed is not None
    assert report.conformed.conservation["routes"]["rows_deduplicated"] == 1


def _bad_latitude(good_tables, every: int):
    stops = good_tables["stops"].with_columns(
        pl.when(pl.int_range(pl.len()) % every == 0)
        .then(pl.lit("bad"))
        .otherwise(pl.col("stop_lat").cast(pl.String))
        .alias("stop_lat")
    )
    return {**good_tables, "stops": stops}


def test_a_few_unusable_coordinates_are_tolerated(good_tables):
    report = validate_snapshot("v", _bad_latitude(good_tables, 10_000))
    assert report.passed, report.failures
    assert "stops.stop_lat.invalid" in _checks(report, "warnings")


def test_too_many_unusable_coordinates_reject_the_snapshot(good_tables):
    assert "stops.stop_lat.invalid" in _checks(
        validate_snapshot("v", _bad_latitude(good_tables, 10))
    )


def test_unparseable_optional_value_is_a_warning_not_a_failure(good_tables):
    tables = dict(good_tables)
    st = tables["stop_times"].with_columns(pl.lit("07:00:00").alias("arrival_time"))
    st[0, "arrival_time"] = "soon"
    tables["stop_times"] = st
    report = validate_snapshot("v", tables)
    assert report.passed
    assert "stop_times.arrival_time.invalid" in _checks(report, "warnings")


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
    assert "transfers.from_stop_id.unresolved" in warned
    assert "frequencies.trip_id.unresolved" in warned


def test_service_without_calendar_information_warns(good_tables, optional_tables):
    tables = {**good_tables, **optional_tables}
    trips = tables["trips"].clone()
    trips[0, "service_id"] = "UNSCHEDULED"
    tables["trips"] = trips
    report = validate_snapshot("v", tables)
    assert report.passed
    assert "trips.service_id.unresolved" in _checks(report, "warnings")


def test_optional_table_present_but_missing_its_required_columns_fails(good_tables):
    tables = {**good_tables, "calendar": pl.DataFrame({"service_id": ["S"]})}
    assert "calendar.start_date.missing_column" in _checks(validate_snapshot("v", tables))
