from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.city import CITIES_FILE, BoundingBox, CityError, get_city, load_cities

ENTRY = """
[[city]]
id = "{id}"
name = "Testville"
country = "CH"
source = "ch-opentransportdata"
[city.boundary]
type = "{kind}"
min_lat = 47.0
max_lat = 47.5
min_lon = 8.0
max_lon = 8.5
"""


def _file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "cities.toml"
    path.write_text(text)
    return path


def test_the_listed_zurich_is_the_box_the_site_has_used_since_v1():
    zurich = get_city("zurich")
    assert (zurich.name, zurich.country, zurich.source) == (
        "Zürich",
        "CH",
        "ch-opentransportdata",
    )
    assert zurich.boundary == BoundingBox(47.32, 47.46, 8.44, 8.63)
    assert CITIES_FILE.exists()


def test_a_box_says_which_positions_are_inside_and_treats_a_missing_one_as_outside():
    box = BoundingBox(47.0, 47.5, 8.0, 8.5)
    frame = pl.DataFrame({"lat": [47.2, 46.9, None, 47.2], "lon": [8.2, 8.2, 8.2, 9.0]})
    assert frame.select(box.contains("lat", "lon").alias("in"))["in"].to_list() == [
        True,
        False,
        False,
        False,
    ]


def test_cities_are_read_by_id(tmp_path):
    path = _file(tmp_path, ENTRY.format(id="a", kind="bbox") + ENTRY.format(id="b", kind="bbox"))
    assert list(load_cities(path)) == ["a", "b"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (ENTRY.format(id="a", kind="bbox") * 2, "listed twice"),
        (ENTRY.format(id="Not Ok", kind="bbox"), "lower case"),
        (ENTRY.format(id="a", kind="polygon"), "not supported"),
        (ENTRY.format(id="a", kind="bbox").replace('name = "Testville"\n', ""), "lacks name"),
        (ENTRY.format(id="a", kind="bbox").replace("max_lat = 47.5", "max_lat = 46.0"), "range"),
        (ENTRY.format(id="a", kind="bbox").replace("min_lon = 8.0\n", ""), "lacks min_lon"),
    ],
)
def test_a_malformed_list_is_refused_with_the_reason(tmp_path, text, message):
    with pytest.raises(CityError, match=message):
        load_cities(_file(tmp_path, text))


def test_an_unknown_city_names_the_known_ones(tmp_path):
    path = _file(tmp_path, ENTRY.format(id="a", kind="bbox"))
    with pytest.raises(CityError, match="known: a"):
        get_city("nowhere", path)
