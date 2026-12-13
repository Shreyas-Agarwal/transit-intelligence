from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform import validate as validate_module
from ingestion.transform.export_web import ExportError, _holds, export_web, main
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot

EXCERPT = Path(__file__).parent / "fixtures" / "real_excerpt"
VERSION = "gtfs_fp2026_20261210"


@pytest.fixture
def graph(tmp_path, monkeypatch) -> Path:
    """A graph snapshot built from the real excerpt."""
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})
    monkeypatch.setenv("GTFS_S_RAW_DIR", str(tmp_path / "bronze"))
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(tmp_path / "graph"))
    monkeypatch.setenv("GTFS_S_SILVER_CASCADE_DIR", str(tmp_path / "cascade"))
    shutil.copytree(EXCERPT, tmp_path / "bronze" / VERSION)
    result = transform_snapshot(Snapshot(version=VERSION, path=tmp_path / "bronze" / VERSION))
    assert result.graph_path is not None
    return result.graph_path


def test_export_holds_every_station_edge_and_weight_the_map_reads(graph, tmp_path):
    meta = export_web(tmp_path / "web")

    edges = pl.read_parquet(tmp_path / "web" / "edges.parquet")
    nodes = pl.read_parquet(tmp_path / "web" / "nodes.parquet")
    weights = pl.read_parquet(tmp_path / "web" / "weights.parquet")
    assert edges.height == meta["edges"] == pl.read_parquet(graph / "edges.parquet").height
    assert edges["coordinates"].null_count() == 0
    assert set(edges["source_station_key"]) <= set(nodes["station_key"])
    assert weights.columns == ["edge_key", "dow", "band", "trips_per_day"]
    assert set(weights["edge_key"]) <= set(edges["edge_key"])
    assert {"inside", "betweenness"} <= set(nodes.columns)
    assert "mean_runtime_s" in edges.columns
    walks = pl.read_parquet(tmp_path / "web" / "walks.parquet")
    contexts = pl.read_parquet(tmp_path / "web" / "contexts.parquet")
    cuts = pl.read_parquet(tmp_path / "web" / "cuts.parquet")
    stations = set(nodes["station_key"])
    assert set(walks["source_station_key"]) | set(walks["target_station_key"]) <= stations
    assert contexts.height == 3 * 6 * 3
    assert set(cuts["station_key"]) <= stations
    assert set(cuts["cut_station_keys"].explode(empty_as_null=False)) <= stations
    assert meta["snapshot"] == VERSION and meta["static_snapshots"] == 1
    weekday = contexts.filter(
        (pl.col("day") == "weekdays") & (pl.col("band") == "all") & (pl.col("walk_m") == 250)
    )
    assert meta["weak_points"] == {
        "walk_m": 250,
        "stations_cut": weekday["station_cuts"].item(),
        "stations": weekday["stations"].item(),
    }
    # No experiments were run, so there is nothing to say about holds.
    assert "holds" not in meta
    assert json.loads((tmp_path / "web" / "meta.json").read_text()) == meta


def test_the_quoted_holds_come_from_the_delay_profiles(tmp_path):
    rows = [
        {"delay_s": delay, "share_reaching_nobody": share}
        for delay, share in ((180, 0.71), (300, 0.534549), (480, 0.209441))
    ]
    delay = tmp_path / "delay.json"
    delay.write_text(json.dumps({"profiles": {"duration_hour": 7, "duration": rows}}))

    assert _holds(delay) == {
        "hour": 7,
        "reaching_nobody": [{"minutes": 5, "share": 0.5345}, {"minutes": 8, "share": 0.2094}],
    }


def test_facts_file_matches_the_exported_metadata(graph, tmp_path):
    facts = tmp_path / "facts.json"
    assert main(["--out", str(tmp_path / "web"), "--facts", str(facts)]) == 0
    assert facts.read_text() == (tmp_path / "web" / "meta.json").read_text()


@pytest.mark.parametrize(
    ("file", "content", "message"),
    [
        ("contract.json", {"contract_version": "2"}, "transform it again"),
        ("suitability.json", {"network_construction": {"status": "unsuitable"}}, "unsuitable"),
    ],
)
def test_an_outdated_or_unfit_snapshot_is_not_exported(graph, tmp_path, file, content, message):
    (graph / file).write_text(json.dumps(content))

    with pytest.raises(ExportError, match=message):
        export_web(tmp_path / "web")
    assert not (tmp_path / "web").exists()


def test_no_snapshot_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(tmp_path / "none"))
    with pytest.raises(ExportError, match="run the transform first"):
        export_web(tmp_path / "web")
