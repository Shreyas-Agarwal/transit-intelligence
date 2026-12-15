from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.identity import build_identity_map, load_station_aliases
from ingestion.transform.ids import stable_key
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC

HEADER = "entity_type,external_scheme,external_id,canonical_id,reason,first_snapshot\n"


def _file(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "aliases.csv"
    path.write_text(HEADER + "".join(f"{r}\n" for r in rows))
    return path


def test_the_committed_alias_file_is_valid():
    assert load_station_aliases("gtfs_fp2026_20261210") == {}


def test_an_alias_applies_from_its_first_snapshot(tmp_path):
    path = _file(tmp_path, "station,didok,2,1,renumbered,gtfs_fp2026_20260801")
    assert load_station_aliases("gtfs_fp2026_20260701", path) == {}
    assert load_station_aliases("gtfs_fp2026_20260801", path) == {("didok", "2"): "1"}


@pytest.mark.parametrize(
    "rows",
    [
        ("station,didok,3,2,x,v1", "station,didok,2,1,x,v1"),  # chain
        ("station,didok,2,1,x,v1", "station,didok,2,4,x,v1"),  # two targets
        ("line,route_id,2,1,x,v1",),  # unsupported entity
    ],
)
def test_ambiguous_aliases_are_refused(tmp_path, rows):
    with pytest.raises(ValueError):
        load_station_aliases("v2", _file(tmp_path, *rows))


def test_identity_map_links_external_ids_to_internal_keys():
    key = stable_key(SRC, "station", "1")
    stops = pl.DataFrame(
        {
            "station_id_basis": ["didok", "didok"],
            "source_station_id": ["1", "2"],
            "station_id": ["1", "1"],
            "station_key": [key, key],
        }
    )
    routes = pl.DataFrame({"route_id": ["R"], "agency_id": ["A"], "line_key": [5]})
    out = build_identity_map(stops, routes)
    assert out.rows() == [
        ("line", "route_id", "R", "A", 5),
        ("station", "didok", "1", "1", key),
        ("station", "didok", "2", "1", key),
    ]
