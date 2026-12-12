from __future__ import annotations

import polars as pl

from ingestion.transform.subset import build_zurich_subset

# Small, hand-crafted universe: 2 Zurich stops, 2 non-Zurich stops.
STOPS = pl.DataFrame(
    {
        "stop_id": ["Z1", "Z2", "X1", "X2"],
        "stop_name": ["Zürich HB", "Zürich Oerlikon", "Bern", "Basel"],
        "stop_lat": [47.378, 47.411, 46.949, 47.547],
        "stop_lon": [8.540, 8.544, 7.439, 7.590],
    }
)
ROUTES = pl.DataFrame({"route_id": ["R1", "R2"], "agency_id": ["A1", "A1"]})
# T_INTERNAL only ever touches Zurich stops; T_CROSSING touches one of each;
# T_IGNORED never touches a Zurich stop at all, so it shouldn't appear anywhere
# in the Zurich universe.
TRIPS = pl.DataFrame(
    {
        "trip_id": ["T_INTERNAL", "T_CROSSING", "T_IGNORED"],
        "route_id": ["R1", "R2", "R1"],
        "service_id": ["SVC1", "SVC1", "SVC1"],
    }
)
STOP_TIMES = pl.DataFrame(
    {
        "trip_id": ["T_INTERNAL", "T_INTERNAL", "T_CROSSING", "T_CROSSING", "T_IGNORED"],
        "stop_id": ["Z1", "Z2", "Z1", "X1", "X2"],
        "stop_sequence": [1, 2, 1, 2, 1],
    }
)


def _tables(**extra: pl.DataFrame) -> dict[str, pl.DataFrame]:
    return {
        "stops": STOPS,
        "routes": ROUTES,
        "trips": TRIPS,
        "stop_times": STOP_TIMES,
        **extra,
    }


def _dimensions(stops: pl.DataFrame) -> dict[str, tuple[str, str]]:
    return {
        r["stop_id"]: (r["geographic_scope"], r["network_relation"])
        for r in stops.iter_rows(named=True)
    }


def test_stops_keeps_every_row_and_classifies_both_dimensions():
    subset = build_zurich_subset(_tables())
    assert _dimensions(subset.stops) == {
        "Z1": ("inside", "internal"),
        "Z2": ("inside", "internal"),
        # X1 is visited by T_CROSSING, which also visits an inside stop.
        "X1": ("outside", "boundary"),
        # X2 is only ever visited by T_IGNORED, which touches no inside stop.
        "X2": ("outside", "external"),
    }


def test_geography_and_network_are_independent():
    stops = pl.concat(
        [
            STOPS,
            # Inside the box but nothing calls there; on a regional trip but unlocated.
            pl.DataFrame(
                {
                    "stop_id": ["UNSERVED", "NOWHERE"],
                    "stop_name": ["u", "n"],
                    "stop_lat": [47.38, None],
                    "stop_lon": [8.54, None],
                }
            ),
        ]
    )
    st = pl.concat(
        [
            STOP_TIMES,
            pl.DataFrame({"trip_id": ["T_CROSSING"], "stop_id": ["NOWHERE"], "stop_sequence": [3]}),
        ]
    )
    out = _dimensions(build_zurich_subset({**_tables(), "stops": stops, "stop_times": st}).stops)
    assert out["UNSERVED"] == ("inside", "external")
    assert out["NOWHERE"] == ("unknown", "boundary")


def test_internal_stops_are_those_inside_the_boundary():
    subset = build_zurich_subset(_tables())
    assert sorted(subset.internal_stops["stop_id"]) == ["Z1", "Z2"]
    assert "geographic_scope" not in subset.internal_stops.columns


def test_trip_universe_excludes_trips_with_no_zurich_stop():
    subset = build_zurich_subset(_tables())
    assert sorted(subset.trips["trip_id"]) == ["T_CROSSING", "T_INTERNAL"]
    assert "T_IGNORED" not in subset.trip_ids["trip_id"].to_list()


def test_route_universe_derived_from_zurich_trips():
    subset = build_zurich_subset(_tables())
    # R1 is reachable via T_INTERNAL (and T_IGNORED, which doesn't count) —
    # both R1 and R2 belong to the Zurich universe because each is used by at
    # least one Zurich trip.
    assert sorted(subset.routes["route_id"]) == ["R1", "R2"]


def test_internal_vs_crossing_classification():
    subset = build_zurich_subset(_tables())
    assert subset.internal_trips["trip_id"].to_list() == ["T_INTERNAL"]
    assert subset.crossing_trips["trip_id"].to_list() == ["T_CROSSING"]


def test_route_classification_matches_its_trips():
    subset = build_zurich_subset(_tables())
    # R1 carries only T_INTERNAL (within the Zurich universe) -> internal.
    # R2 carries only T_CROSSING -> crossing. Neither is mixed here.
    assert subset.internal_routes["route_id"].to_list() == ["R1"]
    assert subset.crossing_routes["route_id"].to_list() == ["R2"]
    assert subset.mixed_routes.height == 0


def test_optional_tables_absent_yield_none_and_are_skipped_by_artifacts():
    subset = build_zurich_subset(_tables())
    assert subset.calendar is None
    assert subset.calendar_dates is None
    assert subset.agencies is None
    assert subset.frequencies is None
    assert "calendar" not in subset.artifacts()
    assert "agencies" not in subset.artifacts()


def test_optional_tables_present_are_subset_and_included_in_artifacts():
    agency = pl.DataFrame({"agency_id": ["A1", "A2"], "agency_name": ["Agency 1", "Agency 2"]})
    calendar = pl.DataFrame({"service_id": ["SVC1", "SVC_UNUSED"], "monday": [1, 1]})

    subset = build_zurich_subset(_tables(agency=agency, calendar=calendar))

    assert subset.agencies is not None
    assert subset.agencies["agency_id"].to_list() == ["A1"]
    assert subset.calendar is not None
    assert subset.calendar["service_id"].to_list() == ["SVC1"]
    assert "agencies" in subset.artifacts()
    assert "calendar" in subset.artifacts()
