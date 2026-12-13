from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from ingestion.transform.resilience import Cut, cut_impacts, find_cuts, walk_links

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "cuts.json").read_text())
CHAIN = [(1, 2), (2, 3), (3, 4)]
ALL = {1, 2, 3, 4, 5, 6}


def pairs(rows: list[list[int]]) -> list[tuple[int, int]]:
    return [(a, b) for a, b in rows]


def test_the_shared_fixture():
    found = find_cuts(pairs(FIXTURE["rides"]), pairs(FIXTURE["walks"]), set(FIXTURE["inside"]))

    assert (found.stations, found.links) == (FIXTURE["stations"], FIXTURE["links"])
    assert [{"station": c.station, "cut": list(c.cut)} for c in found.station_cuts] == FIXTURE[
        "station_cuts"
    ]
    assert [
        {"station": c.station, "link": c.link, "cut": list(c.cut)} for c in found.link_cuts
    ] == FIXTURE["link_cuts"]


def test_a_chain_is_cut_at_every_inner_station_and_a_ring_nowhere():
    chain = find_cuts(CHAIN, [], ALL)
    ring = find_cuts([*CHAIN, (4, 1)], [], ALL)

    assert [c.station for c in chain.station_cuts] == [2, 3]
    assert len(chain.link_cuts) == 3
    assert ring.station_cuts == [] and ring.link_cuts == []


def test_the_one_link_between_two_clusters_is_a_cut():
    left, right = [(1, 2), (2, 3), (3, 1)], [(4, 5), (5, 6), (6, 4)]

    found = find_cuts([*left, *right, (3, 4)], [], ALL)

    assert found.link_cuts == [Cut(3, 4, (4, 5, 6))]
    assert [c.station for c in found.station_cuts] == [3, 4]


def test_a_non_stop_link_keeps_the_far_side_reachable():
    found = find_cuts([*CHAIN, (1, 3)], [], ALL)

    assert [c.station for c in found.station_cuts] == [3]


def test_walking_replaces_a_link_and_a_walk_alone_adds_no_station():
    found = find_cuts(CHAIN, [(1, 3), (2, 1), (4, 5)], ALL)

    assert [c.station for c in found.station_cuts] == [3]
    # 1-2 can be walked, so losing the ride there cuts nothing.
    assert [(c.station, c.link) for c in found.link_cuts] == [(3, 4)]
    assert found.stations == 4


def test_only_cuts_that_strand_a_station_inside_are_reported():
    # Station 4 hangs off a ring, and is the only one outside.
    spur = [(1, 2), (2, 3), (3, 1), (3, 4)]

    found = find_cuts(spur, [], {1, 2, 3})

    assert found.station_cuts == [] and found.link_cuts == []
    assert find_cuts(spur, [], {4}).station_cuts == [Cut(3, None, (4,))]


def test_an_empty_network_has_no_cuts():
    assert find_cuts([], [(1, 2)], ALL).stations == 0


def stations(*positions: tuple[int, float, float]) -> pl.DataFrame:
    return pl.DataFrame(
        positions, schema=["station_key", "station_lat", "station_lon"], orient="row"
    )


def transfers(*rows: tuple[int, int, int | None]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={
            "source_station_key": pl.Int64,
            "target_station_key": pl.Int64,
            "min_transfer_time_s": pl.Int32,
        },
        orient="row",
    )


def test_walks_are_the_feeds_transfers_and_the_pairs_within_reach():
    # About 111 m, 334 m and 2.2 km north of station 1.
    nodes = stations((1, 47.0, 8.0), (2, 47.001, 8.0), (3, 47.003, 8.0), (4, 47.02, 8.0))

    walks = walk_links(nodes, transfers((4, 1, 300), (1, 4, 240)), max_m=250)

    assert walks.select("source_station_key", "target_station_key", "from_feed").rows() == [
        (1, 2, False),
        (1, 4, True),
        (2, 3, False),
    ]
    by_pair = {(r["source_station_key"], r["target_station_key"]): r for r in walks.to_dicts()}
    assert 110 < by_pair[1, 2]["distance_m"] < 112
    assert abs(by_pair[1, 2]["walk_s"] - by_pair[1, 2]["distance_m"] * 1.3 / 1.2) < 1e-9
    assert by_pair[1, 4]["walk_s"] == 240


def test_walks_cross_grid_cells():
    nodes = stations((1, 47.0, 7.999), (2, 47.0, 8.001))

    assert walk_links(nodes, transfers(), max_m=200).height == 1


def network(*weights: tuple[int, int, str, float]):
    """A chain 1-2-3 (edges 10 and 20); `weights` are `(edge, dow, band, trips)`."""
    edges = pl.DataFrame(
        {"edge_key": [10, 20], "source_station_key": [1, 2], "target_station_key": [2, 3]}
    )
    frame = pl.DataFrame(
        weights,
        schema={
            "edge_key": pl.Int64,
            "dow": pl.Int8,
            "band": pl.String,
            "trips_per_day": pl.Float64,
        },
        orient="row",
    )
    return edges, frame


def no_walks() -> pl.DataFrame:
    return walk_links(stations((1, 47.0, 8.0)), transfers())


def test_a_link_exists_only_where_it_averages_a_trip_a_day():
    # Edge 10 runs every weekday morning; edge 20 only on Mondays, a fifth of a trip a day.
    mornings = [(10, dow, "am_peak", 3.0) for dow in range(1, 6)]
    edges, weights = network(*mornings, (20, 1, "am_peak", 1.0), (20, 6, "midday", 2.0))

    contexts, cuts = cut_impacts(edges, weights, no_walks(), {1, 2, 3})

    served = {
        (r["day"], r["band"]): r["stations"]
        for r in contexts.filter(pl.col("walk_m") == 0).to_dicts()
    }
    assert served["weekdays", "am_peak"] == served["weekdays", "all"] == 2
    assert served["saturday", "midday"] == served["saturday", "all"] == 2
    assert served["sunday", "all"] == 0
    assert contexts.height == 3 * 6 * 3
    assert cuts.filter(pl.col("day") == "weekdays", pl.col("kind") == "station").height == 0


def test_a_cut_is_reported_with_its_departures():
    runs = [(edge, 6, "midday", trips) for edge, trips in ((10, 4.0), (20, 2.0))]
    edges, weights = network(*runs)

    contexts, cuts = cut_impacts(edges, weights, no_walks(), {1, 2, 3})

    row = cuts.filter(
        pl.col("day") == "saturday",
        pl.col("band") == "midday",
        pl.col("walk_m") == 250,
        pl.col("kind") == "station",
    ).to_dicts()
    assert [(r["station_key"], r["stations_cut"], r["cut_station_keys"]) for r in row] == [
        (2, 1, [3])
    ]
    # Station 3 has no departure: the only trips towards it leave station 2.
    assert row[0]["departures_cut"] == 0.0 and row[0]["has_outside"] is False
    saturday = contexts.filter(
        pl.col("day") == "saturday", pl.col("band") == "midday", pl.col("walk_m") == 250
    ).to_dicts()[0]
    assert saturday["departures"] == 6.0 and saturday["station_cuts"] == 1
