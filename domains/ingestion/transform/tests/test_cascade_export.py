from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from ingestion.transform import cascade_experiments
from ingestion.transform.cascade_export import export_delays, latest_experiments
from tests.test_cascade_sweep import BOX, DAY, _silver


def _experiments(tmp_path: Path, monkeypatch) -> Path:
    """The experiments run over the tiny day of the sweep tests."""
    silver = tmp_path / "static" / "v1"
    silver.mkdir(parents=True)
    _silver(silver)
    (tmp_path / "static" / "latest").symlink_to("v1")
    pl.DataFrame(
        {
            "station_id": ["A", "B", "C", "X", "unused"],
            "station_name": ["Aplatz", "Bplatz", "Cplatz", "Xdorf", "Elsewhere"],
            "station_lat": [47.37, 47.38, 47.39, 47.0, 46.0],
            "station_lon": [8.54, 8.55, 8.56, 8.0, 7.0],
        }
    ).write_parquet(silver / "stations.parquet")
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "static"))
    monkeypatch.setenv("GTFS_S_SILVER_CASCADE_DIR", str(tmp_path / "cascade"))
    assert (
        cascade_experiments.main(
            ["--city", "zurich-v1", "--date", str(DAY), "--hour", "7", "--workers", "1"]
        )
        == 0
    )
    found = latest_experiments(tmp_path / "cascade" / "zurich-v1", "v1")
    assert found is not None
    return found


def test_the_day_is_written_with_numbers_the_browser_can_index_by(tmp_path, monkeypatch):
    experiments = _experiments(tmp_path, monkeypatch)
    out = tmp_path / "web"

    assert export_delays(out, tmp_path / "static" / "v1", experiments, BOX) == str(DAY)

    calls = pl.read_parquet(out / "delay_calls.parquet")
    trips = pl.read_parquet(out / "delay_trips.parquet")
    stations = pl.read_parquet(out / "delay_stations.parquet")
    assert calls.height == 10
    assert calls["trip"].is_sorted() and calls["trip"].max() == trips.height - 1
    # Only stations that are called at, numbered in order.
    assert stations["name"].to_list() == ["Aplatz", "Bplatz", "Cplatz", "Xdorf"]
    assert calls["station"].max() == 3
    # The bus runs out and then back with one vehicle.
    out_trip, back = trips["headsign"].to_list().index("B"), trips["headsign"].to_list().index("X")
    assert trips["next_trip"][out_trip] == back
    assert trips["next_trip"].to_list().count(-1) == 3


def test_the_profiles_come_from_the_experiments(tmp_path, monkeypatch):
    experiments = _experiments(tmp_path, monkeypatch)

    export_delays(tmp_path / "web", tmp_path / "static" / "v1", experiments, BOX)

    data = json.loads((tmp_path / "web" / "delay.json").read_text())
    profiles = data["profiles"]
    assert data["date"] == str(DAY)
    assert data["assumptions"]["headway_s"] == 60
    assert profiles["time"] == [[7, profiles["time"][0][1]]]
    assert [row["delay_s"] for row in profiles["duration"]] == sorted(
        row["delay_s"] for row in profiles["duration"]
    )
    # No station of the tiny day has enough cases to be ranked.
    assert profiles["places"] == {"7": [], "11": [], "17": [], "20": []}


def test_no_experiments_means_no_delay_files(tmp_path):
    assert latest_experiments(tmp_path, "v1") is None
