"""Suitability by use (ADR 0016 section 7): the same defect matters differently
depending on where it falls and what the data is wanted for."""

from __future__ import annotations

import json

import polars as pl

from ingestion.transform.analytics import articulation_points
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.reliability import Check
from ingestion.transform.snapshots import Snapshot
from ingestion.transform.suitability import FactsCollector, NetworkFacts, assess

from .conftest import write_snapshot


def _status(result: dict[str, dict[str, object]]) -> dict[str, object]:
    return {use: verdict["status"] for use, verdict in result.items()}


def test_articulation_points_are_the_stations_that_hold_the_network_together():
    # A triangle A-B-C with a tail C-D-E: C and D are cut vertices.
    links = [("A", "B"), ("B", "C"), ("C", "A"), ("C", "D"), ("D", "E")]
    assert articulation_points(links) == {"C", "D"}
    assert articulation_points([("A", "B"), ("B", "C"), ("C", "A")]) == set()


class _Graph:
    """A line H - M - X: H is the busiest station, M the only bridge."""

    node_metrics = pl.DataFrame(
        {"station_id": ["H", "M", "X"], "strength_in": [9.0, 2.0, 1.0], "strength_out": [0.0] * 3}
    )
    edges = pl.DataFrame({"source_station_id": ["H", "M"], "target_station_id": ["M", "X"]})
    transfer_edges = edges.clear()


def test_a_defective_bridge_blocks_simulation_but_not_the_network(monkeypatch):
    monkeypatch.setattr("ingestion.transform.suitability.HUB_COUNT", 1)
    facts = NetworkFacts(defective_stations=frozenset({"M"}))
    status = _status(assess([], facts, _Graph()))  # pyright: ignore[reportArgumentType]
    assert status["cascading_failure_simulation"] == "unsuitable"
    assert status["network_construction"] == "suitable"


def test_a_defective_hub_blocks_everything_built_on_the_network(monkeypatch):
    monkeypatch.setattr("ingestion.transform.suitability.HUB_COUNT", 1)
    facts = NetworkFacts(defective_stations=frozenset({"H"}))
    status = _status(assess([], facts, _Graph()))  # pyright: ignore[reportArgumentType]
    assert status == {
        "network_construction": "unsuitable",
        "journey_planning": "unsuitable",
        "reliability_analysis": "suitable",
        "cascading_failure_simulation": "unsuitable",
        "realtime_propagation": "suitable",
    }


def test_missing_times_block_reliability_analysis_only():
    status = _status(assess([], NetworkFacts(untimed_event_share=0.02), _Graph()))  # pyright: ignore[reportArgumentType]
    assert status["reliability_analysis"] == "unsuitable"
    assert status["network_construction"] == "suitable"


def test_a_tolerated_defect_degrades_only_the_uses_it_is_relevant_to():
    check = Check("transfers", "from_stop_id", "unresolved", "marked", 1, 100)
    status = _status(assess([check], NetworkFacts(), _Graph()))  # pyright: ignore[reportArgumentType]
    assert status["journey_planning"] == status["cascading_failure_simulation"] == "degraded"
    assert status["network_construction"] == status["reliability_analysis"] == "suitable"


def test_a_station_is_defective_when_enough_of_its_events_are_in_broken_trips():
    stops = pl.DataFrame(
        {"stop_id": ["a", "b"], "station_id": ["A", "B"], "location_state": ["ok", "ok"]}
    )
    collector = FactsCollector(stops, pl.DataFrame({"trip_id": ["T1"]}))
    # Two buckets, as `stop_times` arrives: the share is settled over all of them.
    collector.add(pl.DataFrame({"trip_id": ["T1"], "stop_id": ["a"]}))
    collector.add(pl.DataFrame({"trip_id": ["T2"], "stop_id": ["b"]}))
    collector.set_trips(pl.DataFrame({"sequence_state": ["broken", "ok"]}))
    facts = collector.finish(stops)
    assert facts.defective_stations == {"A"}
    assert facts.broken_trip_share == 0.5


def test_a_network_unsuitable_snapshot_publishes_silver_but_no_graph(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    # S1 is outside the region but on T0, a regional trip: unlocated, it stays a node.
    stops = small_tables["stops"].with_columns(
        pl.when(pl.col("stop_id") == "S1")
        .then(None)
        .otherwise(pl.col("stop_lat"))
        .alias("stop_lat")
    )
    monkeypatch.setattr("ingestion.transform.suitability.HUB_COUNT", 1_000_000)
    path = write_snapshot(bronze_root, "v1", {**small_tables, "stops": stops})

    result = transform_snapshot(Snapshot("v1", path))

    assert result.validation.passed and result.silver_path is not None
    assert result.graph_path is None and not (graph_root / "v1").exists()
    assert result.suitability is not None
    assert result.suitability["network_construction"]["status"] == "unsuitable"
    saved = json.loads((result.silver_path / "suitability.json").read_text())
    assert saved == result.suitability
