"""The pipeline on a real (tiny) excerpt of the nationwide feed — real value
shapes (`25:10:00`, sloid stop ids, `Parent...` stations, extended route types),
which synthetic fixtures can't vouch for. Regenerate with
`tests/fixtures/make_real_excerpt.py`."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform import validate as validate_module
from ingestion.transform.compare import _resolve, compare_snapshots
from ingestion.transform.contract import apply_contract
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot
from ingestion.transform.validate import validate_snapshot

EXCERPT = Path(__file__).parent / "fixtures" / "real_excerpt"


@pytest.fixture(autouse=True)
def _excerpt_is_far_below_the_nationwide_row_count_bounds(monkeypatch):
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})


@pytest.fixture
def silver_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(tmp_path / "graph"))
    monkeypatch.setenv("GTFS_S_SILVER_COMPARE_DIR", str(tmp_path / "compare"))
    return tmp_path


def _raw() -> dict[str, pl.LazyFrame]:
    return {p.stem: pl.scan_parquet(p) for p in EXCERPT.glob("*.parquet")}


def _snapshot(root: Path, version: str, **edits: pl.DataFrame) -> Snapshot:
    path = root / "bronze" / version
    shutil.copytree(EXCERPT, path)
    for name, df in edits.items():
        df.write_parquet(path / f"{name}.parquet")
    return Snapshot(version=version, path=path)


def test_real_excerpt_is_valid_with_no_surprises():
    report = validate_snapshot("excerpt", _raw())
    assert report.passed, report.failures
    assert not report.warnings, report.warnings


def test_real_values_parse_to_the_contract_types():
    typed = {k: v.collect() for k, v in apply_contract(_raw()).items()}
    st = typed["stop_times"]
    assert st.schema["arrival_secs"] == pl.Int32
    assert (
        st.filter(pl.col("arrival_secs") >= 86_400).height > 0
    )  # a real trip that runs past midnight
    assert typed["stops"].schema["stop_lat"] == pl.Float64
    assert typed["calendar"].schema["start_date"] == pl.Date
    assert typed["routes"].schema["route_type"] == pl.Int16


def test_pipeline_builds_the_network_from_real_data(silver_env):
    result = transform_snapshot(_snapshot(silver_env, "gtfs_fp2026_20261210"))

    assert result.validation.passed and result.graph_path is not None
    graph = result.graph_path
    nodes = pl.read_parquet(graph / "nodes.parquet")
    edges = pl.read_parquet(graph / "edges.parquet")
    weights = pl.read_parquet(graph / "edge_weights.parquet")
    stops = pl.read_parquet(result.silver_path / "stops.parquet")  # pyright: ignore[reportOptionalOperand]

    # Platforms collapsed into far fewer stations.
    assert nodes.height < stops.filter(pl.col("network_relation") != "external").height
    assert nodes["station_key"].n_unique() == nodes.height
    assert edges["edge_key"].n_unique() == edges.height
    assert set(edges["mode"]) <= {"rail", "tram", "bus", "metro", "ferry", "cable", "funicular"}
    assert weights.height > 0 and weights["trips_per_day"].min() > 0  # pyright: ignore[reportOperatorIssue]
    assert set(weights["band"]) <= {"night", "am_peak", "midday", "pm_peak", "evening"}

    # Every edge can be drawn, from its source station to its target station.
    geometry = pl.read_parquet(graph / "edge_geometry.parquet")
    assert geometry["edge_key"].to_list() == edges["edge_key"].to_list()
    position = {
        r["station_id"]: [r["station_lon"], r["station_lat"]] for r in nodes.iter_rows(named=True)
    }
    for edge, line in zip(edges.iter_rows(named=True), geometry["coordinates"], strict=True):
        assert line.to_list() == [
            position[edge["source_station_id"]],
            position[edge["target_station_id"]],
        ]
    assert geometry["length_m"].to_list() == pytest.approx(edges["distance_m"].to_list())

    meta = json.loads((graph / "contract.json").read_text())
    assert meta["contract_version"] == "3"
    assert meta["snapshot_version"] == "gtfs_fp2026_20261210"


def test_comparison_reports_removed_and_retimed_trips(silver_env):
    stop_times = pl.read_parquet(EXCERPT / "stop_times.parquet")
    trips = pl.read_parquet(EXCERPT / "trips.parquet")["trip_id"].sort().to_list()
    removed, retimed = trips[0], trips[1]

    changed = stop_times.filter(pl.col("trip_id") != removed).with_columns(
        pl.when(pl.col("trip_id") == retimed)
        .then(pl.lit("23:59:00"))
        .otherwise(pl.col("departure_time"))
        .alias("departure_time")
    )
    new = _snapshot(silver_env, "gtfs_fp2026_20261211", stop_times=changed)
    old = _snapshot(silver_env, "gtfs_fp2026_20261210")
    transform_snapshot(old)
    transform_snapshot(new)

    c = compare_snapshots(old.version, new.version)

    assert c.summary["trips"] == {
        "removed": 1,
        "retimed": 1,
        "unchanged": len(trips) - 2,
    }
    assert c.summary["stations"].get("added", 0) == 0  # pyright: ignore[reportAttributeAccessIssue]
    assert set(c.tables["trip_changes"]["trip_id"]) == {removed, retimed}


def test_comparing_a_snapshot_with_itself_changes_nothing(silver_env):
    snap = _snapshot(silver_env, "gtfs_fp2026_20261210")
    transform_snapshot(snap)
    c = compare_snapshots(snap.version, snap.version)
    assert set(c.summary["trips"]) == {"unchanged"}  # pyright: ignore[reportArgumentType]
    assert c.tables["edge_changes"].is_empty() and c.tables["station_changes"].is_empty()


def test_first_and_last_name_versions_not_the_latest_link(silver_env):
    transform_snapshot(_snapshot(silver_env, "gtfs_fp2026_20261210"))
    assert _resolve("last") == _resolve("first") == "gtfs_fp2026_20261210"
