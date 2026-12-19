from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform import validate as validate_module
from ingestion.transform.city import get_city
from ingestion.transform.city_view import city_view
from ingestion.transform.export_web import ExportError, _holds, export_web, main
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot

EXCERPT = Path(__file__).parent / "fixtures" / "real_excerpt"
VERSION = "gtfs_fp2026_20261210"
# The box of v1.0.0: the excerpt is the stops around Zürich.
CITY = get_city("zurich-v1")


@pytest.fixture
def graph(tmp_path, monkeypatch) -> Path:
    """A graph snapshot built from the real excerpt."""
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})
    monkeypatch.setenv("GTFS_S_RAW_DIR", str(tmp_path / "bronze"))
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(tmp_path / "graph"))
    monkeypatch.setenv("GTFS_S_SILVER_CASCADE_DIR", str(tmp_path / "cascade"))
    monkeypatch.setenv("GTFS_S_SILVER_CITY_DIR", str(tmp_path / "city"))
    shutil.copytree(EXCERPT, tmp_path / "bronze" / VERSION)
    result = transform_snapshot(Snapshot(version=VERSION, path=tmp_path / "bronze" / VERSION))
    assert result.graph_path is not None
    return result.graph_path


def test_export_holds_every_station_edge_and_weight_the_map_reads(graph, tmp_path):
    meta = export_web(tmp_path / "web", CITY)

    edges = pl.read_parquet(tmp_path / "web" / "edges.parquet")
    nodes = pl.read_parquet(tmp_path / "web" / "nodes.parquet")
    weights = pl.read_parquet(tmp_path / "web" / "weights.parquet")
    assert edges.height == meta["edges"]
    assert edges.height <= pl.read_parquet(graph / "edges.parquet").height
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


def test_each_city_has_its_folder_and_the_facts_are_listed_by_city(graph, tmp_path):
    facts = tmp_path / "facts.json"
    out = tmp_path / "web"
    assert main(["zurich-v1", "--out", str(out), "--facts", str(facts)]) == 0
    meta = json.loads((out / "zurich-v1" / "meta.json").read_text())
    assert json.loads(facts.read_text()) == {"zurich-v1": meta}
    assert json.loads((out / "cities.json").read_text()) == {
        "cities": [
            {
                "id": "zurich-v1",
                "name": CITY.name,
                "country": "CH",
                "region": meta["region"],
                "analysis": True,
                "delays": False,
            }
        ]
    }


def test_a_city_listed_twice_is_refused(graph, tmp_path, capsys):
    assert main(["zurich-v1", "zurich-v1", "--out", str(tmp_path / "web")]) == 1
    assert "twice" in capsys.readouterr().err
    assert not (tmp_path / "web").exists()


def test_an_outdated_snapshot_is_not_exported(graph, tmp_path):
    (graph / "contract.json").write_text(json.dumps({"contract_version": "2"}))

    with pytest.raises(ExportError, match="transform it again"):
        export_web(tmp_path / "web", CITY)
    assert not (tmp_path / "web").exists()


def test_a_snapshot_unsuitable_for_the_city_is_not_exported(graph, tmp_path):
    city_view(CITY)  # builds and caches the view
    view = tmp_path / "city" / CITY.id / VERSION / "view.json"
    meta = json.loads(view.read_text())
    meta["suitability"]["network_construction"]["status"] = "unsuitable"
    view.write_text(json.dumps(meta))

    with pytest.raises(ExportError, match="unsuitable"):
        export_web(tmp_path / "web", CITY)
    assert not (tmp_path / "web").exists()


def test_the_metadata_names_the_city_and_the_box_its_map_opens_on(graph, tmp_path):
    meta = export_web(tmp_path / "web", CITY)
    assert meta["city"] == {"id": "zurich-v1", "name": CITY.name, "country": "CH"}
    assert meta["region"] == {
        "min_lat": 47.32,
        "max_lat": 47.46,
        "min_lon": 8.44,
        "max_lon": 8.63,
    }


def test_no_snapshot_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(tmp_path / "none"))
    with pytest.raises(ExportError, match="run the transform first"):
        export_web(tmp_path / "web", CITY)


def test_a_map_only_export_has_no_analysis_or_delay_files(graph, tmp_path):
    out = tmp_path / "web"
    assert main(["zurich-v1", "--map-only", "zurich-v1", "--out", str(out)]) == 0
    assert sorted(p.name for p in (out / "zurich-v1").iterdir()) == [
        "edges.parquet",
        "meta.json",
        "nodes.parquet",
        "weights.parquet",
    ]
    meta = json.loads((out / "zurich-v1" / "meta.json").read_text())
    assert (meta["analysis"], meta["delays"], "weak_points" in meta) == (False, False, False)
    (listed,) = json.loads((out / "cities.json").read_text())["cities"]
    assert (listed["analysis"], listed["delays"]) == (False, False)
