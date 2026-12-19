from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform.places import build_places, normalise_name, places_info

# Zürich HB area, in degrees: 0.001 of latitude is about 111 m.
LAT, LON = 47.378, 8.540


def _nodes(rows: list[tuple[str, str, float, float, int]]) -> pl.DataFrame:
    """`rows`: station_id, station_name, lat, lon, n_stops."""
    return pl.DataFrame(
        {
            "station_id": [r[0] for r in rows],
            "station_name": [r[1] for r in rows],
            "station_lat": [r[2] for r in rows],
            "station_lon": [r[3] for r in rows],
            "n_stops": [r[4] for r in rows],
        },
        schema_overrides={"n_stops": pl.UInt32},
    )


def _transfers(rows: list[tuple[str, str, float]] | None = None) -> pl.DataFrame:
    rows = rows or []
    return pl.DataFrame(
        {
            "source_station_id": [r[0] for r in rows],
            "target_station_id": [r[1] for r in rows],
            "distance_m": [r[2] for r in rows],
        },
        schema={
            "source_station_id": pl.String,
            "target_station_id": pl.String,
            "distance_m": pl.Float64,
        },
    )


def _place_of(station_place: pl.DataFrame) -> dict[str, str]:
    return dict(zip(station_place["station_id"], station_place["place_id"], strict=True))


def test_normalise_name_folds_case_accents_and_punctuation():
    assert normalise_name("Zürich, Bahnhofplatz") == "zurich bahnhofplatz"
    assert normalise_name("  Genève-Cornavin ") == "geneve cornavin"
    assert normalise_name(None) == ""


def test_same_name_within_500_m_is_one_place():
    nodes = _nodes(
        [
            ("1", "Bern, Bahnhof", LAT, LON, 6),
            ("2", "BERN BAHNHOF", LAT + 0.002, LON, 2),  # about 220 m away
        ]
    )
    places, station_place = build_places(nodes, _transfers())
    assert places.height == 1
    assert set(_place_of(station_place).values()) == {"1"}  # the one with most platforms
    assert places["n_stations"].to_list() == [2]
    assert places["n_stops"].to_list() == [8]


def test_same_name_far_apart_is_two_places():
    nodes = _nodes(
        [
            ("1", "Bahnhof", LAT, LON, 1),
            ("2", "Bahnhof", LAT + 0.01, LON, 1),  # about 1.1 km away
        ]
    )
    places, _ = build_places(nodes, _transfers())
    assert places.height == 2


def test_different_names_close_together_stay_apart_without_a_transfer():
    nodes = _nodes([("1", "Bern", LAT, LON, 4), ("2", "Bern, Bahnhof", LAT + 0.001, LON, 1)])
    places, _ = build_places(nodes, _transfers())
    assert places.height == 2


def test_a_short_feed_transfer_joins_different_names():
    nodes = _nodes([("1", "Bern", LAT, LON, 4), ("2", "Bern, Bahnhof", LAT + 0.001, LON, 1)])
    places, station_place = build_places(nodes, _transfers([("1", "2", 120.0)]))
    assert places.height == 1
    assert set(_place_of(station_place).values()) == {"1"}


def test_a_long_feed_transfer_does_not_join():
    nodes = _nodes([("1", "Bern", LAT, LON, 4), ("2", "Zollikofen", LAT + 0.01, LON, 1)])
    places, _ = build_places(nodes, _transfers([("1", "2", 350.0)]))
    assert places.height == 2


def test_chains_join_and_span_shows_it():
    # Three stops of one name 400 m apart: 1-2 and 2-3 are within 500 m, 1-3 is not.
    nodes = _nodes(
        [
            ("1", "Dorf", LAT, LON, 1),
            ("2", "Dorf", LAT + 0.0036, LON, 1),
            ("3", "Dorf", LAT + 0.0072, LON, 1),
        ]
    )
    places, _ = build_places(nodes, _transfers())
    assert places.height == 1
    assert places["span_m"][0] > 700


def test_every_station_is_in_exactly_one_place():
    nodes = _nodes(
        [
            ("1", "A", LAT, LON, 1),
            ("2", "A", LAT + 0.001, LON, 1),
            ("3", "B", LAT + 0.05, LON, 1),
            ("4", "C", LAT + 0.1, LON, 1),
        ]
    )
    places, station_place = build_places(nodes, _transfers([("3", "4", 100.0)]))
    assert station_place.height == nodes.height
    assert places["n_stations"].sum() == nodes.height
    info = places_info(places, station_place)
    assert info["places"] == 2
    assert info["places_with_several_stations"] == 2


def test_a_station_without_coordinates_is_its_own_place():
    nodes = pl.DataFrame(
        {
            "station_id": ["1", "2"],
            "station_name": ["A", "A"],
            "station_lat": [LAT, None],
            "station_lon": [LON, None],
            "n_stops": [1, 1],
        },
        schema_overrides={"n_stops": pl.UInt32},
    )
    places, _ = build_places(nodes, _transfers())
    assert places.height == 2


def test_the_result_does_not_depend_on_row_order():
    rows = [
        ("1", "Bern", LAT, LON, 4),
        ("2", "Bern", LAT + 0.001, LON, 2),
        ("3", "Basel", LAT + 0.5, LON, 3),
    ]
    a = build_places(_nodes(rows), _transfers())
    b = build_places(_nodes(rows[::-1]), _transfers())
    assert a[0].equals(b[0])
    assert a[1].equals(b[1])


def test_places_info_rejects_a_broken_table():
    places = pl.DataFrame({"place_id": ["1"], "n_stations": [1]})
    station_place = pl.DataFrame({"station_id": ["1", "1"], "place_id": ["1", "1"]})
    with pytest.raises(ValueError):
        places_info(places, station_place)
