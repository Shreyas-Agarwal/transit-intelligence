from transit_api.silver import Trip
from transit_api.vehicles import DAY, calendar_day


def trip(operator: str, departure: int) -> Trip:
    times = (departure, departure + 600)
    return Trip(("tram", "4", operator), "", ("A", "B"), times, times)


def test_only_trips_still_running_are_carried_over():
    carried = calendar_day([trip("op", 100)], [trip("op", 3_000), trip("op", DAY - 300)])
    assert [t.departures[0] for t in carried] == [-300, 100]


def test_last_nights_line_is_listed_under_todays_operator():
    carried = calendar_day([trip("new", 100)], [trip("old", DAY - 300)])
    assert {t.line for t in carried} == {("tram", "4", "new")}


def test_a_line_that_no_longer_runs_keeps_its_own_entry():
    carried = calendar_day([], [trip("old", DAY - 300)])
    assert [t.line for t in carried] == [("tram", "4", "old")]
