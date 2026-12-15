from __future__ import annotations

import polars as pl

from ingestion.transform.ids import stable_key
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC
from ingestion.transform.stations import assign_stations, build_stations

STOPS = pl.DataFrame(
    {
        "stop_id": ["Parent8503000", "8503000:0:1", "8503000:0:2", "8503001", "LONER"],
        "stop_name": ["Zürich HB", "Zürich HB", "Zürich HB", "Zürich Stadelhofen", "Nowhere"],
        "stop_lat": [47.378, 47.3781, 47.3779, 47.366, 46.0],
        "stop_lon": [8.540, 8.5401, 8.5399, 8.548, 7.0],
        "location_type": [1, 0, 0, 0, 0],
        "parent_station": [None, "Parent8503000", "Parent8503000", None, None],
        "didok": ["8503000", "8503000", "8503000", "8503001", None],
        "geographic_scope": ["inside", "inside", "outside", "inside", "unknown"],
        "network_relation": ["external", "internal", "boundary", "internal", "external"],
    }
)


def test_platforms_roll_up_to_their_didok_station():
    out = assign_stations(STOPS)
    by_stop = dict(zip(out["stop_id"], out["station_id"], strict=True))
    assert by_stop["8503000:0:1"] == by_stop["8503000:0:2"] == by_stop["Parent8503000"] == "8503000"
    assert by_stop["8503001"] == "8503001"


def test_stop_without_didok_or_parent_is_its_own_station():
    out = assign_stations(STOPS.filter(pl.col("stop_id") == "LONER"))
    assert out["station_id"][0] == "LONER"


def test_station_keys_are_the_documented_stable_keys():
    out = assign_stations(STOPS).filter(pl.col("stop_id") == "8503000:0:1")
    assert out["station_key"][0] == stable_key(SRC, "station", "8503000")
    assert out["stop_key"][0] == stable_key(SRC, "stop", "8503000:0:1")


def test_station_takes_name_and_position_from_its_parent_and_counts_platforms():
    st = build_stations(STOPS).filter(pl.col("station_id") == "8503000").row(0, named=True)
    assert (st["station_name"], st["station_lat"], st["station_lon"]) == (
        "Zürich HB",
        47.378,
        8.540,
    )
    assert st["n_stops"] == 2  # the two platforms, not the parent row


def test_station_dimensions_are_the_strongest_of_its_members():
    stations = build_stations(STOPS)
    found = {
        r["station_id"]: (r["geographic_scope"], r["network_relation"], r["station_id_basis"])
        for r in stations.iter_rows(named=True)
    }
    assert found == {
        "8503000": ("inside", "internal", "didok"),
        "8503001": ("inside", "internal", "didok"),
        "LONER": ("unknown", "external", "stop_id"),
    }


def test_a_missing_parent_does_not_identify_a_station():
    stops = STOPS.filter(pl.col("stop_id") == "LONER").with_columns(
        pl.lit("GHOST").alias("parent_station")
    )
    out = assign_stations(stops)
    assert (out["station_id"][0], out["station_id_basis"][0]) == ("LONER", "stop_id")


def test_an_alias_keeps_the_identity_a_renumbered_station_had():
    out = assign_stations(STOPS, {("didok", "8503001"): "8500000"})
    row = out.filter(pl.col("stop_id") == "8503001").row(0, named=True)
    assert (row["station_id"], row["source_station_id"]) == ("8500000", "8503001")
    assert row["station_key"] == stable_key(SRC, "station", "8500000")


def test_assign_stations_is_idempotent():
    once = assign_stations(STOPS)
    assert once.equals(assign_stations(once))
