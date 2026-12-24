from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.access_dataset import REMOVALS
from ingestion.transform.export_access import export_access

VERSION = "gtfs_fp2027_test"
DATE = dt.date(2027, 1, 19)


def write_figures(folder: Path) -> None:
    share = {
        "origins": 1,
        "possible_pairs": 4,
        "share_30": 0.01,
        "share_60": 0.02,
        "share_90": 0.03,
    }
    (folder / "network.json").write_text(json.dumps({"national": share, "cantons": {"BE": share}}))
    curve = {"gini": 0.5, "lorenz": [[0, 0], [1, 1]]}
    taus = {"r30": curve, "r60": curve, "r90": curve}
    (folder / "inequality.json").write_text(
        json.dumps({"resolutions": {"6": taus, "7": taus, "8": taus}})
    )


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
    write_figures(folder)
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


def add_grid(dataset: Path, broken: bool = False) -> None:
    """A weekday and a Sunday at 06:00 and 12:00, beside the weekday 12:00 baseline."""
    root = dataset / "access" / VERSION
    baseline = root / "reachability" / DATE.isoformat() / "1200"
    for date, time in (("2027-01-19", "0600"), ("2027-01-24", "0600"), ("2027-01-24", "1200")):
        folder = root / "reachability" / date / time
        folder.mkdir(parents=True, exist_ok=True)
        write_figures(folder)
        for res in (6, 7, 8):
            base = pl.read_parquet(baseline / f"hexagons_r{res}.parquet")
            if broken and res == 7:
                base = base.head(1)
            base.with_columns(pl.col("r60") * 2).write_parquet(folder / f"hexagons_r{res}.parquet")
    temporal = root / "temporal"
    temporal.mkdir()
    (temporal / "days.json").write_text('{"weekday": "2027-01-19", "sunday": "2027-01-24"}')
    (temporal / "summary.json").write_text('{"national": {"floor": 10}}')
    pl.DataFrame(
        {"station_idx": [0, 0], "day": ["weekday"] * 2, "time": ["06:00", "12:00"]}
    ).write_parquet(temporal / "grid.parquet")
    pl.DataFrame(
        {"station_idx": [0], "station_name": ["Bern"], "evening_ratio": [0.9123456]}
    ).write_parquet(temporal / "stations.parquet")
    pl.DataFrame({"canton": ["CH"], "median_r60": [5.0]}).write_parquet(
        temporal / "cantons.parquet"
    )


def test_exports_a_file_of_values_for_every_cell_of_the_grid(dataset: Path) -> None:
    add_grid(dataset)
    target = export_access(VERSION, DATE, "1200", dataset / "web")

    index = json.loads((target / "index.json").read_text())
    assert index["grid"]["days"] == {"weekday": "2027-01-19", "sunday": "2027-01-24"}
    assert index["grid"]["times"] == ["06:00", "12:00"]
    assert index["grid"]["floor"] == 10
    base = json.loads((target / "cells_r7_weekday_1200.json").read_text())
    assert base["r60"] == [0.0, 1.2]
    assert sorted(base) == ["a30", "a60", "a90", "r30", "r60", "r90"]
    assert json.loads((target / "cells_r6_sunday_0600.json").read_text())["r60"] == [0.0, 2.5]
    temporal_stations = json.loads((target / "temporal_stations.json").read_text())
    assert temporal_stations["evening_ratio"] == [0.912]
    assert json.loads((target / "temporal.json").read_text())["cantons"][0]["canton"] == "CH"
    figures = json.loads((target / "figures.json").read_text())
    assert sorted(figures) == [f"{d}_{t}" for d in ("sunday", "weekday") for t in ("0600", "1200")]
    one = figures["sunday_0600"]
    assert one["share"] == {"CH": [0.01, 0.02, 0.03], "BE": [0.01, 0.02, 0.03]}
    assert one["gini"]["7"] == [0.5, 0.5, 0.5]
    assert len(one["lorenz"]) == 3


def test_hexagons_that_differ_from_the_baseline_stop_the_export(dataset: Path) -> None:
    add_grid(dataset, broken=True)
    with pytest.raises(ValueError, match="other hexagons"):
        export_access(VERSION, DATE, "1200", dataset / "web")


def test_exports_the_closures_that_have_a_map(dataset: Path) -> None:
    root = dataset / "access" / VERSION
    baseline = root / "reachability" / DATE.isoformat() / "1200"
    shutil.copytree(baseline, baseline.with_name("1200_closed_a-b"))
    (root / "closures").mkdir()
    names = [("a-b", "corridor", "A–B"), ("no-change-a", "interchange", "A")]
    scenarios = [{"slug": s, "kind": k, "name": n, "lost": 0.1} for s, k, n in names]
    (root / "closures" / "summary.json").write_text(json.dumps({"scenarios": scenarios}))
    pl.DataFrame({"station_idx": [0], "all": [5.0], "a-b": [2.0]}).write_parquet(
        root / "closures" / "stations.parquet"
    )

    target = export_access(VERSION, DATE, "1200", dataset / "web")
    index = json.loads((target / "index.json").read_text())
    assert index["closed"] == [{"slug": "a-b", "kind": "corridor", "name": "A–B"}]
    closures = json.loads((target / "closures.json").read_text())
    assert list(closures["closed"]) == ["a-b"]
    assert closures["closed"]["a-b"]["cantons"] == [
        {"canton": "BE", "stations": 1, "median_r60": 5.0, "share_under_floor": 1.0}
    ]
    assert len(closures["summary"]["scenarios"]) == 2
    assert json.loads((target / "cells_r7_closed_a-b.json").read_text())["r60"] == [0.0, 1.2]
    stations = json.loads((target / "closures_stations.json").read_text())
    assert stations == {"idx": [0], "all": [5.0], "a-b": [2.0]}


def test_exports_the_network_without_each_mode(dataset: Path) -> None:
    root = dataset / "access" / VERSION
    baseline = root / "reachability" / DATE.isoformat() / "1200"
    for mode in REMOVALS:
        shutil.copytree(baseline, baseline.with_name(f"1200_no_{mode}"))
    timetable = root / "timetable" / DATE.isoformat()
    timetable.mkdir(parents=True)
    (timetable / "meta.json").write_text(json.dumps({"modes": ["bus", "rail"]}))
    (root / "modes").mkdir()
    (root / "modes" / "summary.json").write_text(json.dumps({"journeys": 5}))
    without = {f"{k}_no_{m}": [1.0] for k in ("median_r60", "under_floor") for m in REMOVALS}
    pl.DataFrame({"canton": ["CH"], "stations": [1], **without}).write_parquet(
        root / "modes" / "cantons.parquet"
    )
    pl.DataFrame(
        {"station_idx": [0], "r60": [5.0], **{f"r60_no_{m}": [2.0] for m in REMOVALS}}
    ).write_parquet(root / "modes" / "stations.parquet")

    target = export_access(VERSION, DATE, "1200", dataset / "web")
    index = json.loads((target / "index.json").read_text())
    assert list(index["without"]) == list(REMOVALS)
    assert index["without"]["bus"] == 2**32 - 2
    modes = json.loads((target / "modes.json").read_text())
    assert modes["summary"]["journeys"] == 5
    assert modes["without"]["rail"]["figures"]["share"]["CH"] == [0.01, 0.02, 0.03]
    assert modes["without"]["rail"]["cantons"][0]["median_r60"] == 1.0
    assert json.loads((target / "cells_r7_no_bus.json").read_text())["r60"] == [0.0, 1.2]
    stations = json.loads((target / "modes_stations.json").read_text())
    assert (stations["all"], stations["ferry"]) == ([5.0], [2.0])
