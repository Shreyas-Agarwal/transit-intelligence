from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.export_access import export_access

VERSION = "gtfs_fp2027_test"
DATE = dt.date(2027, 1, 19)


@pytest.fixture
def dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GTFS_S_SILVER_ACCESS_DIR", str(tmp_path / "access"))
    folder = tmp_path / "access" / VERSION / "reachability" / DATE.isoformat() / "1200"
    folder.mkdir(parents=True)
    taus = {f"r{t}": [5.0, 0.0] for t in (30, 60, 90)} | {f"a{t}": [3, 0] for t in (30, 60, 90)}
    pl.DataFrame(
        {
            "station_idx": [0, 1],
            "station_name": ["Bern", "Paris Gare de Lyon"],
            "lat": [46.9488, 48.8443],
            "lon": [7.4392, 2.3735],
            "canton": ["BE", None],
            "in_switzerland": [True, False],
            **taus,
        }
    ).write_parquet(folder / "stations.parquet")
    cells = {
        "cell": ["b", "a"],
        "outline": [[7.0, 46.0, 7.1, 46.0, 7.1, 46.1], [7.2, 46.0, 7.3, 46.0, 7.3, 46.1]],
        "land": [1.0, 0.5],
        "canton": ["BE", "VD"],
        "n_stations": [4, 0],
        **{k: [1.234, 0.0] for k in taus},
    }
    for resolution in (6, 7, 8):
        pl.DataFrame(cells).write_parquet(folder / f"hexagons_r{resolution}.parquet")
    (folder / "inequality.json").write_text('{"resolutions": {}}')
    (folder / "network.json").write_text('{"national": {}}')
    (folder / "diagnostics.json").write_text(
        json.dumps(
            {
                "depart_secs": 43200,
                "window_secs": 1800,
                "step_secs": 300,
                "origins_in_switzerland": 1,
                "destination_places": 1,
                "extremes": {"most_connected": [], "least_connected": []},
            }
        )
    )
    return tmp_path


def test_exports_the_files_the_page_reads(dataset: Path) -> None:
    out = dataset / "web"
    target = export_access(VERSION, DATE, "1200", out)
    assert sorted(p.name for p in target.iterdir()) == [
        "hexagons_r6.json",
        "hexagons_r7.json",
        "index.json",
        "inequality.json",
        "network.json",
        "stations.json",
    ]
    index = json.loads((target / "index.json").read_text())
    assert index["time"] == "12:00"
    assert index["timetable"] == f"{VERSION}/timetable/2027-01-19"
    assert index["map_resolution"] == 7


def test_only_swiss_stations_are_listed_and_cells_are_sorted(dataset: Path) -> None:
    target = export_access(VERSION, DATE, "1200", dataset / "web")
    stations = json.loads((target / "stations.json").read_text())
    assert stations["name"] == ["Bern"]
    assert stations["idx"] == [0]
    hexes = json.loads((target / "hexagons_r7.json").read_text())
    assert hexes["id"] == ["a", "b"]
    assert hexes["outline"][0][0] == 7.2
    assert hexes["r60"] == [0.0, 1.2]


def test_a_second_export_replaces_the_first(dataset: Path) -> None:
    out = dataset / "web"
    export_access(VERSION, DATE, "1200", out)
    (out / "access" / "stale.json").write_text("{}")
    export_access(VERSION, DATE, "1200", out)
    assert not (out / "access" / "stale.json").exists()
