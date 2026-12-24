"""What a closure takes out of a small timetable, and what is made of the engine's answer."""

import json
from pathlib import Path

import polars as pl
import pytest

from ingestion.transform import access_closures as ac
from ingestion.transform.access_dataset import AccessCheckError, dataset_label

A, MID, B, NORTH, HILL = range(5)
NAMES = {A: "A", MID: "Mid", B: "B", NORTH: "North", HILL: "Hill"}


def _service(routes: list[tuple[str, int, list[int]]]) -> ac.Service:
    """`routes`: mode, number of trips, stops."""
    rows = [
        {"route_key": key, "mode": mode, "trip_id": f"{key}-{i}", "day_shift": 0, "first": i * 600}
        for key, (mode, n, _) in enumerate(routes)
        for i in range(n)
    ]
    trips = pl.DataFrame(rows).with_row_index("row")
    return ac.Service(trips, {key: r[2] for key, r in enumerate(routes)}, NAMES)


@pytest.fixture
def service() -> ac.Service:
    return _service(
        [
            ("rail", 4, [A, MID, B]),  # the stopping train
            ("rail", 3, [B, A]),  # the fast one, the other way
            ("rail", 1, [NORTH, MID, B]),  # shares Mid–B
            ("rail", 8, [A, MID, NORTH]),  # most trains over A–Mid go elsewhere
            ("bus", 5, [A, B]),
        ]
    )


def test_a_corridor_is_the_links_that_mostly_serve_it(service: ac.Service) -> None:
    # Mid–B: 4 of 5 trains are A–B trains; A–Mid: 4 of 12; A–B: all of them.
    assert ac.corridor_links(service, A, B) == {(A, B), (MID, B)}
    assert ac.corridor_links(service, A, B, share=0.9) == {(A, B)}


def test_every_train_over_a_closed_link_goes_both_ways_and_no_bus(service: ac.Service) -> None:
    rows = ac.trips_over(service, {(MID, B), (A, B)})
    gone = service.trips.filter(pl.col("row").is_in(rows))
    assert gone["route_key"].unique().sort().to_list() == [0, 1, 2]
    assert len(rows) == 8


def test_a_closure_writes_the_rows_and_the_size_of_the_timetable(
    service: ac.Service, tmp_path: Path
) -> None:
    taken = ac.take_out(ac.Scenario("a-b", "corridor", "A–B", ("A", "B")), service, "v")
    body = json.loads(taken.write(tmp_path / "a-b").read_text())
    assert body["trips"] == 21
    assert len(body["cancelled"]) == 8
    assert body["no_change"] == []


def test_a_corridor_that_leaves_a_direct_train_is_refused() -> None:
    shared = _service([("rail", 1, [A, MID, B]), ("rail", 9, [NORTH, A, MID, B, HILL])])
    ac.take_out(ac.Scenario("s", "corridor", "A–B", ("A", "B")), shared, "v")
    busy = _service(
        [
            ("rail", 1, [A, MID, B]),
            ("rail", 9, [A, MID, NORTH]),
            ("rail", 9, [NORTH, MID, B]),
            ("rail", 1, [A, B]),
        ]
    )
    with pytest.raises(AccessCheckError, match="1 direct trains"):
        ac.take_out(ac.Scenario("s", "corridor", "A–B", ("A", "B")), busy, "v")


def test_links_can_be_named_and_a_wrong_name_or_an_empty_closure_is_refused(
    service: ac.Service,
) -> None:
    def close(*links: tuple[str, str]) -> ac.TakenOut:
        return ac.take_out(ac.Scenario("x", "corridor", "X", links=links), service, "v")

    assert len(close(("B", "Mid")).cancelled) == 5
    with pytest.raises(ValueError, match="similar: Mid"):
        close(("B", "mi"))
    with pytest.raises(AccessCheckError, match="nothing"):
        close(("A", "Hill"))


def test_a_name_two_stations_share_is_refused() -> None:
    twice = ac.Service(_service([("rail", 1, [A, B])]).trips, {0: [A, B]}, {A: "Dorf", B: "Dorf"})
    with pytest.raises(ValueError, match="several"):
        twice.station("Dorf")


def _lines() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "row": range(8),
            "route_key": [0, 0, 0, 1, 1, 2, 2, 3],
            "first": [30, 10, 20, 10, 20, 10, 20, 5],
            "mode": ["tram"] * 7 + ["bus"],
            "line_key": [7, 7, 7, 7, 7, 8, 8, 9],
            "agency_name": ["VB"] * 5 + ["Other"] * 2 + ["VB"],
            "route_short_name": ["7", "7", "7", "7", "7", "8", "8", "9"],
        }
    )


def test_every_second_trip_of_a_pattern_goes_and_the_first_runs() -> None:
    # Pattern 0 leaves at 10 (row 1), 20 (row 2) and 30 (row 0); pattern 1 at 10 and 20.
    assert ac.every_second(_lines(), "VB", "tram") == [2, 4]


def test_a_line_is_removed_whole_if_it_calls_at_the_station() -> None:
    service = ac.Service(_lines(), {0: [A, B], 1: [MID, B], 2: [A, B], 3: [A, B]}, NAMES)
    # Pattern 1 does not call at A, but shares B with a pattern that does.
    assert ac.line_trips(service, _lines(), "VB", "7", A) == [0, 1, 2, 3, 4]
    # The same number elsewhere is another line.
    apart = ac.Service(_lines(), {0: [A, B], 1: [MID, NORTH], 2: [A, B], 3: [A, B]}, NAMES)
    assert ac.line_trips(apart, _lines(), "VB", "7", A) == [0, 1, 2]
    assert ac.line_trips(service, _lines(), "VB", "7", HILL) == []


def test_quantiles_of_the_extra_time() -> None:
    extra = pl.DataFrame({"minutes": [0, 5, 10], "journeys": [50, 40, 10]})
    assert [ac.quantile(extra, q) for q in (0.5, 0.9, 0.95)] == [0, 5, 10]
    assert ac.quantile(extra.clear(), 0.5) is None


def _origins() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "origin_idx": [0, 1, 2],
            "canton": ["ZH", "ZH", "GR"],
            "journeys": [100, 0, 100],
            "lost": [10, 0, 0],
            "diverted": [20, 0, 0],
            "later": [15, 0, 0],
            "r60": [40.0, 0.0, 60.0],
            "r60_after": [20.0, 0.0, 60.0],
        }
    )


def test_the_cantons_and_the_country() -> None:
    table = {r["canton"]: r for r in ac.canton_table(_origins()).to_dicts()}
    assert (table["CH"]["lost"], table["CH"]["r60_lost"]) == (0.05, pytest.approx(0.2))
    assert (table["ZH"]["lost"], table["ZH"]["r60_lost"]) == (0.1, 0.5)
    assert table["GR"]["diverted"] == 0


def test_a_canton_with_no_journeys_loses_nothing() -> None:
    none = _origins().filter(pl.col("origin_idx") == 1)
    row = ac.canton_table(none).to_dicts()[0]
    assert (row["lost"], row["r60_lost"]) == (0, 0)


def test_gains_leave_out_what_is_used_less() -> None:
    table = pl.DataFrame(
        {"station_idx": [1, 2, 3], "before": [5, 5, 0], "after": [9, 1, 4]},
        schema_overrides={"before": pl.UInt64, "after": pl.UInt64},
    )
    assert ac.gains(table)["station_idx"].to_list() == [1, 3]


def test_the_undisturbed_reach_must_be_the_datasets_and_never_smaller_than_the_rest() -> None:
    reach = {f"r{t}{s}": [4.0] for t in (30, 60, 90) for s in ("", "_after")}
    origins = pl.DataFrame({"origin_idx": [0], **reach})
    ac.check_baseline(origins, pl.DataFrame({"station_idx": [0], "base": [4.0]}))
    with pytest.raises(AccessCheckError, match="1 stations"):
        ac.check_baseline(origins, pl.DataFrame({"station_idx": [0], "base": [5.0]}))
    with pytest.raises(AccessCheckError, match="1 stations"):
        ac.check_baseline(origins, pl.DataFrame({"station_idx": [0, 1], "base": [4.0, 4.0]}))
    more = origins.with_columns(r90_after=pl.lit(5.0))
    with pytest.raises(AccessCheckError, match="more with"):
        ac.check_baseline(more, pl.DataFrame({"station_idx": [0], "base": [4.0]}))


def test_the_busiest_link_and_whether_it_is_the_only_one() -> None:
    raw = pl.DataFrame(
        {
            "origin_idx": [0, 1, 2, 3],
            "link_idx": [1, 0, 1, 0],
            "trips": [5, 5, 3, 1],
            "trips_all": [5, 9, 3, 1],
            "r60": [10.0, 10.0, 10.0, 0.0],
            "r60_without": [0.0, 4.0, 8.0, 0.0],
        }
    )
    stations = pl.DataFrame({"station_idx": [0, 1, 2, 3], "canton": ["ZH", "ZH", "GR", "GR"]})
    table = ac.alternatives(raw, stations, NAMES)
    assert table["link_to"].to_list() == ["Mid", "A", "Mid"]
    found = ac.summarise_alternatives(table)
    assert (found["stations"], found["losing_over_half"], found["cut_off"]) == (3, 2, 1)
    assert (found["only_link"], found["losing_over_half_with_other"]) == (2, 1)


def test_interchanges_are_the_top_of_both_lists_once() -> None:
    changes = pl.DataFrame({"station_idx": [0, 1, 2], "changes": [9, 5, 7]})
    central = pl.DataFrame({"station_idx": [0, 1, 2], "betweenness": [0.1, 0.9, 0.8]})
    scenarios, about = ac.interchange_scenarios(changes, central, NAMES, top=2)
    assert [s.no_change for s in scenarios] == [(1,), (2,), (0,)]
    assert scenarios[0].slug == "no-change-mid"
    assert about[2] == {"rank_betweenness": 3, "rank_changes": 1}


def test_names_make_plain_slugs() -> None:
    assert ac.slugify("Zürich HB–Genève") == "zurich-hb-geneve"
    assert dataset_label(43200, closed="a-b") == "1200_closed_a-b"
    slugs = [s.slug for s in (*ac.CORRIDORS, *ac.SERVICES)]
    assert len(set(slugs)) == len(slugs) == 12
