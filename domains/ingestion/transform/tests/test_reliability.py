"""The reliability model (ADR 0016): what is quarantined, marked, isolated and
counted, on small hand-built tables (values as strings, as Bronze stores them)."""

from __future__ import annotations

import json

import polars as pl

from ingestion.transform import reliability
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.reliability import Check, apply_limits, conform
from ingestion.transform.snapshots import Snapshot

from .conftest import write_snapshot


def _tables(**overrides: pl.DataFrame) -> dict[str, pl.LazyFrame]:
    tables = {
        "stops": pl.DataFrame(
            {
                "stop_id": ["A", "B", "C"],
                "stop_name": ["A", "B", "C"],
                "stop_lat": ["47.37", "47.38", "47.39"],
                "stop_lon": ["8.54", "8.55", "8.56"],
            }
        ),
        "routes": pl.DataFrame({"route_id": ["R"]}),
        "trips": pl.DataFrame({"trip_id": ["T"], "route_id": ["R"], "service_id": ["S"]}),
        "stop_times": pl.DataFrame(
            {"trip_id": ["T"] * 3, "stop_id": ["A", "B", "C"], "stop_sequence": ["1", "2", "3"]}
        ),
        "calendar_dates": pl.DataFrame(
            {"service_id": ["S"], "date": ["20260805"], "exception_type": ["1"]}
        ),
        **overrides,
    }
    return {name: df.lazy() for name, df in tables.items()}


def _by_id(checks: list[Check]) -> dict[str, Check]:
    return {c.check_id: c for c in checks}


def test_clean_tables_report_nothing():
    assert conform(_tables()).checks == []


def test_a_row_without_an_identifier_is_quarantined_and_rows_are_conserved():
    stops = pl.DataFrame(
        {
            "stop_id": ["A", " ", None],
            "stop_name": ["A", "x", "y"],
            "stop_lat": ["47.37"] * 3,
            "stop_lon": ["8.54"] * 3,
        }
    )
    out = conform(_tables(stops=stops))

    assert out.tables["stops"].collect()["stop_id"].to_list() == ["A"]
    assert out.conservation["stops"] == {
        "rows_bronze": 3,
        "rows_quarantined": 2,
        "rows_deduplicated": 0,
        "rows_conformed": 1,
    }
    assert _by_id(out.checks)["stops.stop_id.missing"].affected == 2
    assert out.quarantine["stops"].height == 2


def test_counts_cover_every_row_even_when_samples_are_capped(monkeypatch):
    monkeypatch.setattr(reliability, "QUARANTINE_SAMPLE_ROWS", 2)
    monkeypatch.setattr(reliability, "RECORDS_PER_CHECK", 1)
    monkeypatch.setattr(reliability, "SCAN_CHUNK_ROWS", 2)
    routes = pl.DataFrame({"route_id": ["R", "", "", "", "", ""]})

    out = conform(_tables(routes=routes))

    assert _by_id(out.checks)["routes.route_id.missing"].affected == 5
    assert out.conservation["routes"]["rows_quarantined"] == 5
    assert out.quarantine["routes"].height == 2
    assert sum(r.height for r in out.records) == 1


def test_a_stop_with_unusable_coordinates_is_kept_with_its_state():
    stops = pl.DataFrame(
        {
            "stop_id": ["A", "B", "C"],
            "stop_name": ["A", "B", "C"],
            "stop_lat": ["47.37", "", "900"],
            "stop_lon": ["8.54"] * 3,
        }
    )
    out = conform(_tables(stops=stops))
    assert out.tables["stops"].collect()["location_state"].to_list() == ["ok", "missing", "invalid"]


def test_defects_of_one_field_count_together_against_its_limit():
    checks = [
        Check("trips", "route_id", d, "marked", 6, 10_000, reject_limit=0.001)
        for d in ("missing", "unresolved")
    ]
    assert {c.severity for c in apply_limits(checks)} == {reliability.Severity.FATAL}


def test_trips_with_a_hole_in_their_stop_order_are_listed():
    st = pl.DataFrame(
        {"trip_id": ["T"] * 3, "stop_id": ["A", "B", "C"], "stop_sequence": ["1", "x", "3"]}
    )
    out = conform(_tables(stop_times=st))
    assert out.broken_trips["trip_id"].to_list() == ["T"]
    assert _by_id(out.checks)["stop_times.stop_sequence.broken_trip"].affected == 1


def test_a_lost_calendar_exception_leaves_its_service_marked_incomplete():
    dates = pl.DataFrame(
        {"service_id": ["S", "S"], "date": ["20260805", "oops"], "exception_type": ["1", "2"]}
    )
    out = conform(_tables(calendar_dates=dates))
    assert out.incomplete_services["service_id"].to_list() == ["S"]
    assert out.tables["calendar_dates"].collect().height == 1


def test_unknown_columns_keep_their_values_and_reserved_names_are_set_aside():
    routes = pl.DataFrame({"route_id": ["R"], "mode": ["hovercraft"], "colour_hint": [7]})

    out = conform(_tables(routes=routes))

    kept = out.tables["routes"].collect()
    assert kept.columns == ["route_id", "src_mode", "colour_hint"]
    assert kept.row(0) == ("R", "hovercraft", 7)
    assert kept.schema["colour_hint"] == pl.Int64
    assert {c.field for c in out.checks if c.defect == "unknown_column"} == {"mode", "colour_hint"}


def test_unresolved_references_are_marked_on_silver_rows(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    trips = small_tables["trips"].clone()
    trips[0, "route_id"] = "GHOST"
    path = write_snapshot(bronze_root, "v1", {**small_tables, "trips": trips})

    result = transform_snapshot(Snapshot("v1", path))

    assert result.silver_path is not None and result.diagnostics_path is not None
    silver = pl.read_parquet(result.silver_path / "trips.parquet")
    state = silver.filter(pl.col("trip_id") == "T0")["route_id_state"].to_list()
    assert state == ["unresolved"]
    records = pl.read_parquet(result.diagnostics_path / "records.parquet")
    assert records.filter(pl.col("check_id") == "trips.route_id.unresolved").rows() == [
        ("trips.route_id.unresolved", "trips.parquet", "T0", "GHOST")
    ]


def test_a_rejected_snapshot_still_persists_diagnostics_and_versions(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    trips = small_tables["trips"].clone()
    trips[1, "trip_id"] = trips[0, "trip_id"]
    feed_info = pl.DataFrame({"feed_version": ["20260805"]})
    path = write_snapshot(
        bronze_root, "v1", {**small_tables, "trips": trips, "feed_info": feed_info}
    )

    result = transform_snapshot(Snapshot("v1", path))

    assert result.silver_path is None and result.diagnostics_path is not None
    manifest = json.loads((result.diagnostics_path / "manifest.json").read_text())
    assert manifest["outcome"] == "rejected"
    assert manifest["snapshot_id"] == "v1"
    assert manifest["source_feed_version"] == "20260805"
    assert manifest["contract_version"] == "4"
    assert manifest["transform_version"] and len(manifest["input_sha256"]) == 64
    checks = pl.read_parquet(result.diagnostics_path / "checks.parquet")
    assert "fatal" in checks["severity"].to_list()
