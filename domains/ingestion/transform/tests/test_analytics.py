from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform.analytics import compute_analytics


def _graph(pairs: list[tuple[str, str, int]]) -> tuple[pl.DataFrame, pl.DataFrame]:
    ids = sorted({s for a, b, _ in pairs for s in (a, b)})
    nodes = pl.DataFrame(
        {"station_id": ids, "station_key": list(range(len(ids))), "station_name": ids}
    )
    edges = pl.DataFrame(
        {
            "source_station_id": [a for a, _, _ in pairs],
            "target_station_id": [b for _, b, _ in pairs],
            "mode": ["bus"] * len(pairs),
            "trip_count": [t for _, _, t in pairs],
        }
    )
    return nodes, edges


def test_degrees_and_strength():
    nodes, edges = _graph([("A", "B", 10), ("B", "C", 5), ("A", "C", 1)])
    metrics, _, _ = compute_analytics(nodes, edges)
    a = metrics.filter(pl.col("station_id") == "A").row(0, named=True)
    c = metrics.filter(pl.col("station_id") == "C").row(0, named=True)
    assert (a["out_degree"], a["in_degree"], a["degree"]) == (2, 0, 2)
    assert (c["in_degree"], c["strength_in"]) == (2, 6.0)


def test_pagerank_is_a_distribution_and_favours_the_sink():
    nodes, edges = _graph([("A", "B", 1), ("B", "C", 1), ("C", "B", 1)])
    metrics, _, _ = compute_analytics(nodes, edges)
    assert metrics["pagerank"].sum() == pytest.approx(1.0)
    ranks = dict(zip(metrics["station_id"], metrics["pagerank"], strict=True))
    assert ranks["B"] > ranks["A"]


def test_betweenness_finds_the_bridge():
    # A -> B -> C: B is the only station on the shortest path A -> C.
    nodes, edges = _graph([("A", "B", 1), ("B", "C", 1)])
    metrics, _, info = compute_analytics(nodes, edges)
    scores = dict(zip(metrics["station_id"], metrics["betweenness"], strict=True))
    assert scores["B"] > 0 and scores["A"] == 0 and scores["C"] == 0
    assert info["betweenness_pivots"] == 3  # exact: every station was a pivot


def test_corridors_combine_directions_and_rank_by_weight():
    nodes, edges = _graph([("A", "B", 3), ("B", "A", 4), ("B", "C", 1)])
    _, corridors, _ = compute_analytics(nodes, edges)
    top = corridors.row(0, named=True)
    assert {top["station_a_id"], top["station_b_id"]} == {"A", "B"}
    assert top["trip_count"] == 7


def test_empty_graph_does_not_crash():
    nodes = pl.DataFrame(
        schema={"station_id": pl.String, "station_key": pl.Int64, "station_name": pl.String}
    )
    edges = pl.DataFrame(
        schema={
            "source_station_id": pl.String, "target_station_id": pl.String,
            "mode": pl.String, "trip_count": pl.UInt32,
        }
    )  # fmt: skip
    metrics, corridors, _ = compute_analytics(nodes, edges)
    assert metrics.is_empty() and corridors.is_empty()


def test_components_weak_vs_strong():
    # A <-> B form a cycle; C is only reachable from B; D-E are a separate island.
    nodes, edges = _graph([("A", "B", 1), ("B", "A", 1), ("B", "C", 1), ("D", "E", 1)])
    metrics, _, info = compute_analytics(nodes, edges)
    by = {r["station_id"]: r for r in metrics.iter_rows(named=True)}
    assert info["weak_components"] == 2 and info["largest_weak_component_nodes"] == 3
    assert by["A"]["weak_component"] == by["B"]["weak_component"] == by["C"]["weak_component"] == 0
    assert by["D"]["weak_component"] == by["E"]["weak_component"] == 1
    assert by["A"]["strong_component"] == by["B"]["strong_component"] == 0  # the cycle
    assert by["C"]["strong_component"] != by["A"]["strong_component"]
    assert info["strong_components"] == 4  # {A,B}, {C}, {D}, {E}


def test_shortest_path_validation_passes_on_a_correct_graph():
    from ingestion.transform.analytics import validate_traversal

    chain = [[1], [2], [3], []]  # 0 -> 1 -> 2 -> 3
    result = validate_traversal(chain)
    assert result["traversal_violations"] == 0
    assert result["traversal_edges_checked"] == 3
    assert result["traversal_triples_checked"] > 0


def test_shortest_path_validation_detects_a_broken_traversal(monkeypatch):
    from ingestion.transform import analytics

    real_bfs = analytics._bfs

    def off_by_one(adj, source):
        return [d + 1 if d > 0 else d for d in real_bfs(adj, source)]

    monkeypatch.setattr(analytics, "_bfs", off_by_one)
    assert analytics.validate_traversal([[1], [2], [3], []])["traversal_violations"] > 0


def test_walking_transfers_join_components_that_riding_edges_leave_apart():
    # A rail island (R1-R2) and a tram island (T1-T2), linked only by walking R2 <-> T1.
    nodes, edges = _graph([("R1", "R2", 1), ("T1", "T2", 1)])
    walk = pl.DataFrame({"source_station_id": ["R2", "T1"], "target_station_id": ["T1", "R2"]})
    _, _, ride = compute_analytics(nodes, edges)
    _, _, both = compute_analytics(nodes, edges, walk)
    assert ride["weak_components"] == 2
    assert both["weak_components"] == 1 and both["weak_components_ride_only"] == 2
