from transit_api.compare import compare_days, match_lines
from transit_api.silver import Run


def run(stations: str, *departures: int) -> Run:
    ids = tuple(stations)
    return Run(ids, departures or tuple(range(len(ids))))


def one(old: list[Run], new: list[Run]):
    key = ("tram", "4", "op")
    (change,) = compare_days({key: old} if old else {}, {key: new} if new else {})
    return change


def test_identical_days_are_unchanged():
    day = [run("ABC"), run("CBA")]
    change = one(day, list(reversed(day)))
    assert change.status == "unchanged"
    assert (change.runs_added, change.runs_removed) == (0, 0)


def test_line_on_one_day_only_is_added_or_removed():
    assert one([], [run("AB")]).status == "added"
    assert one([run("AB")], []).status == "removed"


def test_new_times_are_a_schedule_change():
    change = one([run("ABC", 0, 60, 120)], [run("ABC", 300, 360, 420)])
    assert change.status == "schedule_changed"
    assert (change.runs_added, change.runs_removed) == (1, 1)


def test_one_extra_identical_trip_is_counted():
    change = one([run("AB")], [run("AB"), run("AB")])
    assert change.status == "schedule_changed"
    assert (change.runs_added, change.runs_removed) == (1, 0)


def test_extension_reports_what_was_gained():
    change = one([run("AB")], [run("ABC")])
    assert change.status == "route_changed"
    assert change.stations_gained == {"C"}
    assert change.segments_gained == {("B", "C")}
    assert change.segments_kept == {("A", "B")}
    assert not change.segments_lost


def test_skipping_a_stop_is_a_route_change():
    change = one([run("ABC")], [run("AC")])
    assert change.status == "route_changed"
    assert change.stations_lost == {"B"}
    assert change.segments_lost == {("A", "B"), ("B", "C")}


def test_an_occasional_trip_does_not_change_the_route():
    usual = [run("ABC", t, t + 1, t + 2) for t in range(20)]
    change = one([*usual, run("ABD", 99, 100, 101)], usual)
    assert change.status == "schedule_changed"
    assert not change.stations_lost and not change.segments_lost
    assert (change.old_off_route, change.new_off_route) == (1, 0)
    assert change.runs_removed == 1


def test_a_branch_with_a_tenth_of_the_trips_is_part_of_the_route():
    usual = [run("ABC", t, t + 1, t + 2) for t in range(9)]
    change = one([*usual, run("ABD", 99, 100, 101)], usual)
    assert change.status == "route_changed"
    assert change.stations_lost == {"D"}


def test_reissued_operator_id_is_still_the_same_line():
    pairs = match_lines(
        {("tram", "4", "old"): [run("ABCD")]}, {("tram", "4", "new"): [run("ABCE")]}
    )
    assert pairs == [(("tram", "4", "old"), ("tram", "4", "new"))]


def test_same_number_in_another_town_is_a_different_line():
    changes = compare_days(
        {("bus", "1", "here"): [run("AB")]}, {("bus", "1", "there"): [run("XY")]}
    )
    assert sorted(c.status for c in changes) == ["added", "removed"]


def test_lines_sort_by_number():
    day = {("bus", n, "op"): [run("AB")] for n in ["31", "4", "12"]}
    assert [c.line for c in compare_days(day, day)] == ["4", "12", "31"]
