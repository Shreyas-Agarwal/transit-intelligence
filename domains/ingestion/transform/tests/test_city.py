from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform.city import (
    CITIES_FILE,
    BoundingBox,
    CityError,
    Polygon,
    Union,
    get_city,
    load_cities,
    read_geojson,
)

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


def test_zurich_is_the_municipality_and_airport_and_zurich_v1_the_old_box():
    v1 = get_city("zurich-v1")
    assert v1.boundary == BoundingBox(47.32, 47.46, 8.44, 8.63)
    zurich = get_city("zurich")
    assert (zurich.name, zurich.country, zurich.source) == ("Zürich", "CH", "ch-opentransportdata")
    assert isinstance(zurich.boundary, Union)
    kinds = [type(part) for part in zurich.boundary.parts]
    assert kinds == [Polygon, BoundingBox]
    assert CITIES_FILE.exists()


def test_every_listed_city_has_a_boundary_that_covers_its_own_station():
    centres = {
        "zurich": (47.3779, 8.5403),  # Zürich HB
        "bern": (46.9490, 7.4392),
        "lausanne": (46.5168, 6.6291),
        "geneve": (46.2102, 6.1424),  # Cornavin
        "interlaken": (46.6905, 7.8693),  # Interlaken Ost
    }
    for city_id, (lat, lon) in centres.items():
        frame = pl.DataFrame({"lat": [lat], "lon": [lon]})
        inside = frame.select(get_city(city_id).boundary.contains("lat", "lon").alias("x"))["x"][0]
        assert inside, city_id


def test_the_municipality_excludes_its_suburbs_but_the_airport_box_adds_the_airport():
    zurich = get_city("zurich").boundary
    frame = pl.DataFrame(
        {
            "lat": [47.3779, 47.4001, 47.4504, 47.4800],
            "lon": [8.5403, 8.6200, 8.5637, 8.6000],
        }
    )  # HB, Dübendorf, the airport station, Kloten town
    assert frame.select(zurich.contains("lat", "lon").alias("x"))["x"].to_list() == [
        True,
        False,
        True,
        False,
    ]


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
        (ENTRY.format(id="a", kind="circle"), "not supported"),
        (ENTRY.format(id="a", kind="geojson"), "lacks file"),
        (ENTRY.format(id="a", kind="union"), "needs parts"),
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


SQUARE = [[8.0, 47.0], [8.4, 47.0], [8.4, 47.4], [8.0, 47.4], [8.0, 47.0]]
HOLE = [[8.1, 47.1], [8.2, 47.1], [8.2, 47.2], [8.1, 47.2], [8.1, 47.1]]


def _geojson(tmp_path, geometry) -> Path:
    path = tmp_path / "area.geojson"
    path.write_text(json.dumps({"type": "Feature", "geometry": geometry}))
    return path


def _inside(area, points):
    frame = pl.DataFrame({"lat": [p[0] for p in points], "lon": [p[1] for p in points]})
    return frame.select(area.contains("lat", "lon").alias("x"))["x"].to_list()


def test_a_polygon_holds_what_is_in_it_and_not_what_is_in_its_hole_or_its_box_corner(tmp_path):
    area = read_geojson(
        _geojson(tmp_path, {"type": "Polygon", "coordinates": [SQUARE, HOLE]}), "area"
    )
    assert _inside(area, [(47.3, 8.3), (47.15, 8.15), (46.9, 8.2), (47.3, 8.5)]) == [
        True,
        False,
        False,
        False,
    ]


def test_a_multipolygon_is_inside_any_of_its_pieces_and_a_missing_position_is_outside(tmp_path):
    far = [[9.0, 46.0], [9.2, 46.0], [9.2, 46.2], [9.0, 46.2], [9.0, 46.0]]
    area = read_geojson(
        _geojson(tmp_path, {"type": "MultiPolygon", "coordinates": [[SQUARE], [far]]}), "area"
    )
    assert _inside(area, [(47.2, 8.2), (46.1, 9.1), (46.5, 8.5), (None, 8.2)]) == [
        True,
        True,
        False,
        False,
    ]


def test_a_boundary_file_that_is_missing_or_not_a_polygon_is_refused(tmp_path):
    with pytest.raises(CityError, match="cannot be read"):
        read_geojson(tmp_path / "nope.geojson", "nope")
    with pytest.raises(CityError, match="not a polygon"):
        read_geojson(_geojson(tmp_path, {"type": "Point", "coordinates": [8, 47]}), "p")


def test_a_union_is_inside_any_part():
    union = Union((BoundingBox(47.0, 47.1, 8.0, 8.1), BoundingBox(46.0, 46.1, 7.0, 7.1)))
    assert _inside(union, [(47.05, 8.05), (46.05, 7.05), (45.0, 7.05)]) == [True, True, False]


def test_a_city_file_reads_its_boundaries_from_the_boundaries_folder_beside_it(tmp_path):
    (tmp_path / "boundaries").mkdir()
    (tmp_path / "boundaries" / "area.geojson").write_text(
        json.dumps({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [SQUARE]}})
    )
    path = _file(
        tmp_path,
        ENTRY.format(id="a", kind="geojson").replace(
            "[city.boundary]", '[city.boundary]\nfile = "area.geojson"'
        ),
    )
    boundary = load_cities(path)["a"].boundary
    assert isinstance(boundary, Polygon)
    assert boundary.describe()["file"] == "area.geojson"
