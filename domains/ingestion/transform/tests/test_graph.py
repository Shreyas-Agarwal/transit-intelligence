from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from ingestion.transform.graph import NODE_COLUMNS, build_transit_graph
from ingestion.transform.ids import stable_key
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC


def _stops(rows: dict[str, tuple[str, float, float, str]]) -> pl.DataFrame:
    """`rows`: stop_id -> (stop_name, stop_lat, stop_lon, network_relation). With no
    `didok`/`parent_station`, every stop is its own station (station_id = stop_id)."""
    return pl.DataFrame(
        {
            "stop_id": list(rows.keys()),
            "stop_name": [v[0] for v in rows.values()],
            "stop_lat": [v[1] for v in rows.values()],
            "stop_lon": [v[2] for v in rows.values()],
            **_dimensions([v[3] for v in rows.values()]),
        }
    )


def _dimensions(relations: list[str]) -> dict[str, list[str]]:
    """Both classification columns for stops described by their network relation."""
    return {
        "geographic_scope": ["inside" if r == "internal" else "outside" for r in relations],
        "network_relation": relations,
    }


def _tables(trips: pl.DataFrame, stop_times: pl.DataFrame, **extra: pl.DataFrame):
    return {"trips": trips, "stop_times": stop_times, **extra}


def _pairs(edges: pl.DataFrame) -> set[tuple[str, str]]:
    return set(zip(edges["source_station_id"], edges["target_station_id"], strict=True))


def _edge(edges: pl.DataFrame, source: str, target: str) -> dict | None:
    row = edges.filter(
        (pl.col("source_station_id") == source) & (pl.col("target_station_id") == target)
    )
    return None if row.height == 0 else row.to_dicts()[0]


def _simple(stop_ids: list[str], types: list[str], trip="T1", route="R1"):
    stops = _stops(
        {
            s: (s, float(i), float(i), t)
            for i, (s, t) in enumerate(zip(stop_ids, types, strict=True))
        }
    )
    trips = pl.DataFrame({"trip_id": [trip], "route_id": [route]})
    n = len(stop_ids)
    stop_times = pl.DataFrame(
        {"trip_id": [trip] * n, "stop_id": stop_ids, "stop_sequence": list(range(1, n + 1))}
    )
    return stops, trips, stop_times


def test_simple_trip_produces_consecutive_directed_edges():
    stops, trips, st = _simple(["A", "B", "C"], ["internal"] * 3)
    graph = build_transit_graph(_tables(trips, st), stops)
    assert _pairs(graph.edges) == {("A", "B"), ("B", "C")}


def test_reverse_direction_is_a_distinct_edge():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1", "T2"], "route_id": ["R1", "R1"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2"],
            "stop_id": ["A", "B", "B", "A"],
            "stop_sequence": [1, 2, 1, 2],
        }
    )
    assert _pairs(build_transit_graph(_tables(trips, st), stops).edges) == {("A", "B"), ("B", "A")}


def test_boundary_to_external_edge_is_dropped():
    stops, trips, st = _simple(["A", "B", "C"], ["internal", "boundary", "external"])
    assert _pairs(build_transit_graph(_tables(trips, st), stops).edges) == {("A", "B")}


def test_external_to_boundary_edge_entering_network_is_kept_the_rest_dropped():
    stops, trips, st = _simple(["A", "B", "C"], ["external", "boundary", "internal"])
    assert _pairs(build_transit_graph(_tables(trips, st), stops).edges) == {("B", "C")}


def test_multiple_trips_on_the_same_edge_aggregate_trip_count():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1", "T2", "T3"], "route_id": ["R1"] * 3})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2", "T3", "T3"],
            "stop_id": ["A", "B"] * 3,
            "stop_sequence": [1, 2] * 3,
        }
    )
    graph = build_transit_graph(_tables(trips, st), stops)
    edge = _edge(graph.edges, "A", "B")
    assert edge is not None and edge["trip_count"] == 3
    assert graph.edges.height == 1


def test_multiple_routes_on_the_same_edge_aggregate_route_count():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1", "T2"], "route_id": ["R1", "R2"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2"],
            "stop_id": ["A", "B", "A", "B"],
            "stop_sequence": [1, 2, 1, 2],
        }
    )
    edge = _edge(build_transit_graph(_tables(trips, st), stops).edges, "A", "B")
    assert edge is not None and (edge["route_count"], edge["trip_count"]) == (2, 2)


def test_external_stop_never_appears_as_a_node():
    stops, trips, st = _simple(["A", "B", "C"], ["internal", "boundary", "external"])
    assert sorted(build_transit_graph(_tables(trips, st), stops).nodes["station_id"]) == ["A", "B"]


def test_node_attributes_come_from_the_station():
    stops = _stops(
        {
            "A": ("Zürich HB", 47.378, 8.540, "internal"),
            "B": ("Winterthur", 47.500, 8.724, "boundary"),
        }
    )
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]})
    st = pl.DataFrame({"trip_id": ["T1", "T1"], "stop_id": ["A", "B"], "stop_sequence": [1, 2]})
    nodes = build_transit_graph(_tables(trips, st), stops).nodes
    row = nodes.filter(pl.col("station_id") == "A").to_dicts()[0]
    assert (row["station_name"], row["station_lat"], row["station_lon"]) == (
        "Zürich HB",
        47.378,
        8.540,
    )
    assert row["network_relation"] == "internal"
    assert row["station_key"] == stable_key(SRC, "station", "A")
    assert tuple(nodes.columns) == NODE_COLUMNS


def test_multiple_entries_and_exits_within_one_trip():
    ids = ["X1", "A", "B", "X2", "C", "D", "X3"]
    types = ["external", "internal", "boundary", "external", "internal", "boundary", "external"]
    stops, trips, st = _simple(ids, types)
    graph = build_transit_graph(_tables(trips, st), stops)
    assert _pairs(graph.edges) == {("A", "B"), ("C", "D")}
    assert sorted(graph.nodes["station_id"]) == ["A", "B", "C", "D"]


def test_platforms_collapse_into_one_station_and_platform_hops_are_not_edges():
    stops = pl.DataFrame(
        {
            "stop_id": ["H:1", "H:2", "N"],
            "stop_name": ["Hub", "Hub", "Next"],
            "stop_lat": [47.0, 47.0, 47.1],
            "stop_lon": [8.0, 8.0, 8.1],
            "didok": ["8500001", "8500001", "8500002"],
            **_dimensions(["internal"] * 3),
        }
    )
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]})
    st = pl.DataFrame(
        {"trip_id": ["T1"] * 3, "stop_id": ["H:1", "H:2", "N"], "stop_sequence": [1, 2, 3]}
    )
    graph = build_transit_graph(_tables(trips, st), stops)
    assert sorted(graph.nodes["station_id"]) == ["8500001", "8500002"]
    assert _pairs(graph.edges) == {("8500001", "8500002")}
    assert graph.diagnostics["intra_station_hops"] == 1


def test_mode_comes_from_route_type_and_splits_edges_by_mode():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1", "T2"], "route_id": ["TRAM", "BUS"]})
    routes = pl.DataFrame({"route_id": ["TRAM", "BUS"], "route_type": ["900", "700"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2"],
            "stop_id": ["A", "B"] * 2,
            "stop_sequence": [1, 2] * 2,
        }
    )
    edges = build_transit_graph(_tables(trips, st, routes=routes), stops).edges
    assert sorted(edges["mode"]) == ["bus", "tram"]
    assert edges["edge_key"].n_unique() == 2


def test_edge_key_is_the_documented_stable_key_and_deterministic():
    stops, trips, st = _simple(["A", "B"], ["internal", "internal"])
    first = build_transit_graph(_tables(trips, st), stops).edges
    second = build_transit_graph(_tables(trips, st), stops).edges
    assert first["edge_key"].to_list() == second["edge_key"].to_list()
    assert first["edge_key"][0] == stable_key(SRC, "edge", "A", "B", "other")


def test_runtime_and_distance_are_derived_from_times_and_coordinates():
    stops = _stops({"A": ("A", 47.0, 8.0, "internal"), "B": ("B", 47.0, 8.1, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1", "T2"], "route_id": ["R1", "R1"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2"],
            "stop_id": ["A", "B", "A", "B"],
            "stop_sequence": [1, 2, 1, 2],
            "departure_secs": [3600, 3720, 7200, 7380],
            "arrival_secs": [3600, 3720, 7200, 7380],
        }
    )
    edge = _edge(build_transit_graph(_tables(trips, st), stops).edges, "A", "B")
    assert edge is not None
    assert edge["mean_runtime_s"] == 150.0  # (120 + 180) / 2
    assert 7_000 < edge["distance_m"] < 7_800  # 0.1 deg of longitude at 47N is ~7.6 km


def test_duplicate_stop_time_rows_are_tolerated_and_counted():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]})
    st = pl.DataFrame(
        {"trip_id": ["T1"] * 3, "stop_id": ["A", "A", "B"], "stop_sequence": [1, 1, 2]}
    )
    graph = build_transit_graph(_tables(trips, st), stops)
    assert _pairs(graph.edges) == {("A", "B")}
    assert graph.diagnostics["duplicate_stop_time_rows"] == 1


def test_negative_runtime_is_nulled_not_trusted():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1"],
            "stop_id": ["A", "B"],
            "stop_sequence": [1, 2],
            "departure_secs": [5000, 5000],
            "arrival_secs": [5000, 4000],
        }
    )
    graph = build_transit_graph(_tables(trips, st), stops)
    edge = _edge(graph.edges, "A", "B")
    assert edge is not None and edge["mean_runtime_s"] is None
    assert graph.diagnostics["negative_runtime_hops"] == 1


def test_weights_are_average_trips_per_weekday_and_time_band():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame(
        {
            "trip_id": ["T1", "T2", "T3"],
            "route_id": ["R1"] * 3,
            "service_id": ["S"] * 3,
        }
    )
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1", "T2", "T2", "T3", "T3"],
            "stop_id": ["A", "B"] * 3,
            "stop_sequence": [1, 2] * 3,
            # T1, T2 depart in the morning peak; T3 at 23:00 (evening).
            "departure_secs": [25200, 25260, 27000, 27060, 82800, 82860],
            "arrival_secs": [25200, 25260, 27000, 27060, 82800, 82860],
        }
    )
    # The service runs on two Mondays only.
    days = pl.DataFrame(
        {"service_id": ["S", "S"], "date": [dt.date(2026, 8, 3), dt.date(2026, 8, 10)]}
    )

    graph = build_transit_graph(_tables(trips, st), stops, days)

    w = graph.edge_weights
    monday_peak = w.filter((pl.col("dow") == 1) & (pl.col("band") == "am_peak")).row(0, named=True)
    assert monday_peak["trips_per_day"] == 2.0
    assert monday_peak["implied_average_headway_min"] == 90.0  # 180-minute band / 2 trips
    monday_evening = w.filter((pl.col("dow") == 1) & (pl.col("band") == "evening")).row(
        0, named=True
    )
    assert monday_evening["trips_per_day"] == 1.0
    assert w.filter(pl.col("dow") == 2).is_empty()  # never runs on a Tuesday
    edge = _edge(graph.edges, "A", "B")
    assert edge is not None and edge["avg_daily_trips"] == (2.0 + 1.0) / 7


def test_trips_after_midnight_count_in_the_night_band():
    stops = _stops({"A": ("A", 1.0, 1.0, "internal"), "B": ("B", 2.0, 2.0, "internal")})
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"], "service_id": ["S"]})
    st = pl.DataFrame(
        {
            "trip_id": ["T1", "T1"],
            "stop_id": ["A", "B"],
            "stop_sequence": [1, 2],
            "departure_secs": [90600, 90700],  # 25:10 on the service day
            "arrival_secs": [90600, 90700],
        }
    )
    days = pl.DataFrame({"service_id": ["S"], "date": [dt.date(2026, 8, 3)]})
    bands = build_transit_graph(_tables(trips, st), stops, days).edge_weights["band"].to_list()
    assert bands == ["night"]


def test_transfer_edges_link_different_stations_only():
    stops = pl.DataFrame(
        {
            "stop_id": ["A:1", "A:2", "B:1"],
            "stop_name": ["A", "A", "B"],
            "stop_lat": [47.0, 47.0, 47.001],
            "stop_lon": [8.0, 8.0, 8.0],
            "didok": ["1", "1", "2"],
            **_dimensions(["internal"] * 3),
        }
    )
    trips = pl.DataFrame({"trip_id": ["T1"], "route_id": ["R1"]})
    st = pl.DataFrame({"trip_id": ["T1"] * 2, "stop_id": ["A:1", "B:1"], "stop_sequence": [1, 2]})
    transfers = pl.DataFrame(
        {
            "from_stop_id": ["A:1", "A:1", "A:2"],
            "to_stop_id": ["A:2", "B:1", "B:1"],
            "transfer_type": ["2", "2", "3"],  # type 3 = not possible
            "min_transfer_time": ["60", "240", "30"],
        }
    )
    graph = build_transit_graph(_tables(trips, st, transfers=transfers), stops)
    t = graph.transfer_edges
    assert t.height == 1
    row = t.row(0, named=True)
    assert (row["source_station_id"], row["target_station_id"], row["min_transfer_time_s"]) == (
        "1",
        "2",
        240,
    )
    assert 100 < row["distance_m"] < 120


def test_bucketed_edges_match_a_single_pass_reference():
    """Edges are built per `trip_id` hash bucket (to bound memory). Counts must
    equal a plain one-pass computation even though a route's trips, and a
    stop pair's trips, are spread across many buckets."""
    n_trips, n_routes, n_stops = 3_000, 40, 12
    stops = _stops({f"S{i}": (f"Stop {i}", 0.0, 0.0, "internal") for i in range(n_stops)})
    trips = pl.DataFrame(
        {
            "trip_id": [f"T{i}" for i in range(n_trips)],
            "route_id": [f"R{i % n_routes}" for i in range(n_trips)],
        }
    )
    stop_times = pl.DataFrame(
        {
            "trip_id": [f"T{i // 5}" for i in range(n_trips * 5)],
            "stop_id": [f"S{((i // 5) * 3 + i % 5) % n_stops}" for i in range(n_trips * 5)],
            "stop_sequence": [str(i % 5) for i in range(n_trips * 5)],
        }
    )
    reference = (
        stop_times.with_columns(pl.col("stop_sequence").cast(pl.Int64))
        .sort(["trip_id", "stop_sequence"])
        .with_columns(pl.col("stop_id").shift(-1).over("trip_id").alias("target_station_id"))
        .rename({"stop_id": "source_station_id"})
        .drop_nulls("target_station_id")
        .filter(pl.col("source_station_id") != pl.col("target_station_id"))
        .join(trips, on="trip_id")
        .group_by(["source_station_id", "target_station_id"])
        .agg(
            pl.col("route_id").n_unique().cast(pl.UInt32).alias("route_count"),
            pl.col("trip_id").n_unique().cast(pl.UInt32).alias("trip_count"),
        )
        .sort(["source_station_id", "target_station_id"])
    )

    edges = build_transit_graph(_tables(trips, stop_times), stops).edges

    assert edges.height > 0
    got = edges.select("source_station_id", "target_station_id", "route_count", "trip_count")
    assert got.sort(["source_station_id", "target_station_id"]).equals(reference)


@pytest.mark.parametrize("bad_sequence", ["x", "", None])
def test_unusable_stop_sequence_never_joins_the_neighbouring_stops(bad_sequence):
    stops, trips, st = _simple(["A", "B", "C"], ["internal"] * 3)
    st = st.with_columns(pl.Series("stop_sequence", ["1", bad_sequence, "3"], dtype=pl.String))

    graph = build_transit_graph(_tables(trips, st), stops)

    assert graph.edges.is_empty()
    assert graph.diagnostics["broken_sequence_trips"] == 1


def test_one_sequence_number_naming_two_stops_breaks_the_trip():
    stops, trips, st = _simple(["A", "B", "C"], ["internal"] * 3)
    st = st.with_columns(pl.Series("stop_sequence", [1, 2, 2]))

    graph = build_transit_graph(_tables(trips, st), stops)

    assert graph.edges.is_empty()
    assert graph.diagnostics["broken_sequence_trips"] == 1


def test_a_repeated_identical_row_is_deduplicated_not_broken():
    stops, trips, st = _simple(["A", "B"], ["internal"] * 2)
    st = pl.concat([st, st.head(1)])

    graph = build_transit_graph(_tables(trips, st), stops)

    assert _pairs(graph.edges) == {("A", "B")}
    assert graph.diagnostics["duplicate_stop_time_rows"] == 1
    assert graph.diagnostics["broken_sequence_trips"] == 0
