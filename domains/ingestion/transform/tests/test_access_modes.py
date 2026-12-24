"""The network without a mode, on small made-up datasets."""

import json
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform import access_modes as am
from ingestion.transform.access_dataset import (
    ALL_MODES,
    REMOVALS,
    AccessCheckError,
    dataset_label,
    mode_mask,
)

NOON = 12 * 3600
MODES = ["bus", "cable", "funicular", "rail"]


def test_a_removal_clears_the_bits_of_its_modes(tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_text(json.dumps({"modes": MODES}))
    assert mode_mask(tmp_path, None) == ALL_MODES
    assert ALL_MODES - mode_mask(tmp_path, "bus") == 0b0001
    assert ALL_MODES - mode_mask(tmp_path, "cable") == 0b0110
    assert mode_mask(tmp_path, "ferry") == ALL_MODES  # none in this timetable
    assert (dataset_label(NOON), dataset_label(NOON, "bus")) == ("1200", "1200_no_bus")


def _dataset(folder: Path, r60: list[float], a60: list[int]) -> None:
    """Stations 0 and 1 in Switzerland, 2 abroad; each is its own place."""
    folder.mkdir(parents=True)
    counts = {f"{k}{t}": r60 for k in ("r", "typical") for t in (30, 60, 90)}
    pl.DataFrame(
        {
            "station_idx": [0, 1, 2],
            "station_name": ["Dorf", "Berg", "Fern"],
            "lat": [47.0] * 3,
            "lon": [8.0] * 3,
            "canton": ["BE", "VS", None],
            "place_idx": [0, 1, 2],
            "in_switzerland": [True, True, False],
            **counts,
        }
    ).write_parquet(folder / "stations.parquet")
    pl.DataFrame(
        {"place_idx": [0, 1, 2], "in_switzerland": [True, True, False], "a60": a60}
    ).write_parquet(folder / "places.parquet")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    _dataset(tmp_path / "1200", [100.0, 0.0, 50.0], [40, 10, 99])
    for mode in REMOVALS:
        fewer = [25.0, 0.0, 0.0] if mode == "bus" else [100.0, 0.0, 50.0]
        _dataset(tmp_path / f"1200_no_{mode}", fewer, [10, 0, 0] if mode == "bus" else [40, 10, 99])
    return tmp_path


def test_the_loss_is_a_share_of_the_reach_and_undefined_where_there_is_none(folder: Path) -> None:
    out = am.reach_with_and_without(folder, NOON)
    assert out["station_idx"].to_list() == [0, 1]
    assert out["lost_bus"].to_list() == [0.75, None]
    assert out["lost_rail"].to_list() == [0.0, None]


def test_reaching_more_without_a_mode_is_refused(folder: Path) -> None:
    path = folder / "1200_no_rail" / "stations.parquet"
    pl.read_parquet(path).with_columns(pl.col("r60") + 1).write_parquet(path)
    with pytest.raises(AccessCheckError, match="without rail"):
        am.reach_with_and_without(folder, NOON)


def test_a_missing_removal_names_the_command(folder: Path) -> None:
    (folder / "1200_no_tram" / "stations.parquet").unlink()
    with pytest.raises(FileNotFoundError, match="--without tram"):
        am.reach_with_and_without(folder, NOON)


def _kept() -> pl.DataFrame:
    # Place 0 has a bus and a train, place 1 a bus alone.
    kept = {f"kept_{m}": [True, m != "bus"] for m in REMOVALS}
    return pl.DataFrame({"place_idx": [0, 1], **kept}, schema_overrides={"place_idx": pl.Int64})


def test_the_loss_to_places_that_keep_a_service_leaves_out_those_that_go(folder: Path) -> None:
    out = am.loss_to_kept(folder, NOON, _kept())
    assert out["bus"] == {"places_kept": 1, "places_served": 2, "pairs_lost_to_kept": 0.75}
    assert out["rail"] == {"places_kept": 2, "places_served": 2, "pairs_lost_to_kept": 0.0}


def test_a_place_keeps_a_service_if_another_mode_calls(tmp_path: Path) -> None:
    pl.DataFrame({"route_key": [1, 1, 2, 3], "mode": [0, 0, 3, 1]}).write_parquet(
        tmp_path / "trips.parquet"
    )
    pl.DataFrame({"route_key": [1, 1, 2, 3], "station_idx": [0, 1, 0, 2]}).write_parquet(
        tmp_path / "routes.parquet"
    )
    pl.DataFrame({"station_idx": [0, 1, 2], "place_idx": [0, 1, 2]}).write_parquet(
        tmp_path / "stations.parquet"
    )
    out = am.kept_places(tmp_path, MODES)
    assert out["kept_bus"].to_list() == [True, False, True]
    assert out["kept_rail"].to_list() == [True, True, True]
    assert out["kept_cable"].to_list() == [True, True, False]


def _stations(**columns: list[object]) -> pl.DataFrame:
    n = len(columns["place_idx"])
    base: dict[str, object] = {
        "station_idx": list(range(n)),
        "station_name": [f"S{i}" for i in range(n)],
        "canton": ["BE"] * n,
        "r60": [10.0] * n,
        **{f"r60_no_{m}": [10.0] * n for m in REMOVALS},
    }
    ways = {c: pl.Int32 for c in ("rail_any_s", "rail_bus_s", "rail_walk_s")}
    return pl.DataFrame({**base, **columns}, schema_overrides=ways)


def test_a_place_is_fed_by_bus_only_if_it_cannot_walk_to_the_train() -> None:
    stations = _stations(
        place_idx=[0, 1, 1, 2, 3],
        rail_any_s=[0, 600, 700, 1801, None],
        rail_bus_s=[0, 900, 700, 1900, None],
        rail_walk_s=[0, None, None, None, None],
        r60_no_cable=[10.0, 10.0, 4.0, 5.0, 10.0],
    )
    kept = pl.DataFrame({"place_idx": [0, 1, 2], **{f"kept_{m}": [True] * 3 for m in REMOVALS}})
    out = am.place_table(stations, kept)
    assert out["rail_on_foot"].to_list() == [True, False, False, False]
    assert out["bus_feeder"].to_list() == [False, True, False, False]
    assert out["far_from_rail"].to_list() == [False, False, True, True]
    # Place 1 is judged by its better station; place 3 has no service to keep.
    assert out["depends_cable"].to_list() == [False, False, True, False]
    assert out["kept_cable"].to_list() == [True, True, True, False]


def test_interchanges_add_both_directions_of_a_pair() -> None:
    switches = pl.DataFrame(
        {
            "place_idx": [7, 7, 7, 8],
            "left": ["bus", "rail", "tram", "bus"],
            "boarded": ["rail", "bus", "rail", "cable"],
            "switches": [30, 30, 20, 20],
        }
    )
    names = pl.DataFrame({"place_idx": [7, 8], "place_name": ["HB", "Tal"], "canton": ["ZH", "VS"]})
    out = am.interchange_table(switches, names)
    first = out.to_dicts()[0]
    assert (first["place_name"], first["total"], first["main_pair"]) == ("HB", 80, "bus–rail")
    assert (first["main_share"], first["share"]) == (0.75, 0.8)
