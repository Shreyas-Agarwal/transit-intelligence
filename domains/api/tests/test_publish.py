"""The export over the small Silver files of test_api."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from transit_api.main import app
from transit_api.publish import main

from .test_api import MONDAY, TUESDAY, write_city, write_timetable

CONFIG = {
    "cities": ["alpha"],
    "dates": [str(TUESDAY)],
    "pairs": [
        {"old": str(MONDAY), "new": str(TUESDAY)},
        {"old": str(MONDAY), "new": str(MONDAY), "old_timetable": "feed_1"},
    ],
}


@pytest.fixture(autouse=True)
def silver(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(tmp_path / "silver"))
    monkeypatch.setenv("GTFS_S_SILVER_CITY_DIR", str(tmp_path / "city"))
    for version in ("feed_1", "feed_2"):
        write_timetable(tmp_path / "silver", version)
        write_city(tmp_path / "city", "alpha", version, ["A", "B"])


def export(tmp_path: Path, config: object = CONFIG, *extra: str) -> int:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    return main(["--config", str(path), "--out", str(tmp_path / "out"), *extra])


def contents(out: Path) -> dict[str, bytes]:
    return {str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()}


def test_files_are_the_api_responses(tmp_path):
    assert export(tmp_path) == 0
    client = TestClient(app)
    out = tmp_path / "out"
    run = client.get("/api/vehicles", params={"city": "alpha", "date": str(TUESDAY)})
    assert (out / f"alpha/run/{TUESDAY}.json").read_bytes() == run.content
    for pair in CONFIG["pairs"]:
        old = f"{pair['old']}@feed_1" if "old_timetable" in pair else pair["old"]
        answer = client.get("/api/compare", params={"city": "alpha", **pair})
        assert (out / f"alpha/compare/{old}__{pair['new']}.json").read_bytes() == answer.content


def test_the_index_describes_the_files(tmp_path):
    assert export(tmp_path) == 0
    written = contents(tmp_path / "out")
    index = json.loads(written.pop("index.json"))
    assert index["format"] == 2
    (alpha,) = index["cities"]
    assert (alpha["id"], alpha["dates"]) == ("alpha", [str(TUESDAY)])
    assert index["timetables"] == TestClient(app).get("/api/timetables").json()
    assert [p["file"] for p in alpha["pairs"]] == [
        f"alpha/compare/{MONDAY}__{TUESDAY}.json",
        f"alpha/compare/{MONDAY}@feed_1__{MONDAY}.json",
    ]
    assert index["files"] == {
        name: {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        for name, body in written.items()
    }


def test_a_second_export_is_identical(tmp_path):
    assert export(tmp_path) == 0
    first = contents(tmp_path / "out")
    assert export(tmp_path) == 0
    assert contents(tmp_path / "out") == first


def test_what_is_no_longer_listed_is_removed(tmp_path):
    assert export(tmp_path) == 0
    assert export(tmp_path, {"cities": ["alpha"], "dates": [str(MONDAY)], "pairs": []}) == 0
    assert set(contents(tmp_path / "out")) == {"index.json", f"alpha/run/{MONDAY}.json"}


def test_a_date_no_timetable_covers_fails(tmp_path, capsys):
    assert export(tmp_path, {"cities": ["alpha"], "dates": ["2020-01-01"], "pairs": []}) == 1
    assert "No timetable covers 2020-01-01" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_over_the_size_limit_nothing_is_written(tmp_path, capsys):
    assert export(tmp_path, CONFIG, "--max-mb", "0.0001") == 1
    assert "limit" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_another_folder_is_left_alone(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out/notes.txt").write_text("mine")
    assert export(tmp_path) == 1
    assert contents(tmp_path / "out") == {"notes.txt": b"mine"}


def test_labels_reach_the_index_and_not_the_query(tmp_path):
    pair = {"old": str(MONDAY), "new": str(TUESDAY), "label": "A week"}
    config = {
        "cities": ["alpha"],
        "dates": [str(MONDAY)],
        "pairs": [pair],
        "labels": {str(MONDAY): "Holiday"},
    }
    assert export(tmp_path, config) == 0
    index = json.loads((tmp_path / "out/index.json").read_bytes())
    assert index["cities"][0]["labels"] == {str(MONDAY): "Holiday"}
    assert index["cities"][0]["pairs"][0]["label"] == "A week"


def test_a_label_needs_its_date(tmp_path, capsys):
    assert (
        export(
            tmp_path,
            {"cities": ["alpha"], "dates": [], "pairs": [], "labels": {str(MONDAY): "Holiday"}},
        )
        == 1
    )
    assert "not listed" in capsys.readouterr().err


def test_every_city_has_its_own_files_and_the_first_is_the_default(tmp_path):
    for version in ("feed_1", "feed_2"):
        write_city(tmp_path / "city", "gamma", version, ["C"])
    config = {"cities": ["gamma", "alpha"], "dates": [str(TUESDAY)], "pairs": []}
    assert export(tmp_path, config) == 0
    written = contents(tmp_path / "out")
    assert set(written) == {
        "index.json",
        f"gamma/run/{TUESDAY}.json",
        f"alpha/run/{TUESDAY}.json",
    }
    index = json.loads(written["index.json"])
    assert [c["id"] for c in index["cities"]] == ["gamma", "alpha"]
    assert written[f"gamma/run/{TUESDAY}.json"] != written[f"alpha/run/{TUESDAY}.json"]


def test_a_city_dropped_from_the_list_is_removed(tmp_path):
    for version in ("feed_1", "feed_2"):
        write_city(tmp_path / "city", "gamma", version, ["C"])
    both = {"cities": ["alpha", "gamma"], "dates": [str(TUESDAY)], "pairs": []}
    assert export(tmp_path, both) == 0
    assert export(tmp_path, {**both, "cities": ["alpha"]}) == 0
    assert {name.split("/")[0] for name in contents(tmp_path / "out")} == {"index.json", "alpha"}


def test_an_unknown_city_fails(tmp_path, capsys):
    assert export(tmp_path, {**CONFIG, "cities": ["nowhere"]}) == 1
    assert "No city called nowhere" in capsys.readouterr().err


def test_a_city_listed_twice_fails(tmp_path, capsys):
    assert export(tmp_path, {**CONFIG, "cities": ["alpha", "alpha"]}) == 1
    assert "once each" in capsys.readouterr().err
