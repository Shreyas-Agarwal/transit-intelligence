from __future__ import annotations

import heapq
import random

from ingestion.transform.cascade import NO_LANE, NO_PLATFORM, Assumptions, Call, Late, Timetable

PLAIN = Assumptions(occupancy_s=30, clearance_s=30, min_dwell_s=30, min_layover_s=120)


def _trip(trip: int, *stops: tuple[int, int] | tuple[int, int, int]) -> list[Call]:
    """`(platform, arrival)` or `(platform, arrival, departure)` per stop."""
    return [Call(trip, s[0], s[1], s[-1]) for s in stops]


def _by_call(late: list[Late]) -> dict[int, Late]:
    return {entry.call: entry for entry in late}


def test_a_held_vehicle_stays_late_without_slack():
    table = Timetable(_trip(0, (1, 100), (2, 200), (3, 300)), assumptions=PLAIN)

    late = _by_call(table.simulate(0, 180))

    assert late[0].departure == 280
    assert [late[1].arrival, late[2].arrival] == [380, 480]


def test_a_long_scheduled_stop_wins_time_back():
    table = Timetable(_trip(0, (1, 100), (2, 200, 500), (3, 600)), assumptions=PLAIN)

    late = _by_call(table.simulate(0, 180))

    assert late[1].arrival == 380
    assert late[1].departure == 500
    assert 2 not in late


def test_a_held_vehicle_keeps_the_next_one_waiting():
    calls = _trip(0, (1, 100)) + _trip(1, (1, 220), (2, 300))
    table = Timetable(calls, assumptions=PLAIN)

    late = _by_call(table.simulate(0, 300))

    # The first leaves at 400 and the platform is clear at 430.
    assert late[1] == Late(1, 430, 430, 210)
    assert late[2].arrival == 510


def test_a_platform_the_timetable_shares_holds_two():
    calls = _trip(0, (1, 100)) + _trip(1, (1, 100)) + _trip(2, (1, 200))
    table = Timetable(calls, assumptions=PLAIN)

    assert table.capacity[1] == 2
    assert [entry.call for entry in table.simulate(0, 600)] == [0]


def test_stops_without_a_platform_never_conflict():
    calls = _trip(0, (NO_PLATFORM, 100)) + _trip(1, (NO_PLATFORM, 200))
    table = Timetable(calls, assumptions=PLAIN)

    assert [entry.call for entry in table.simulate(0, 600)] == [0]


def test_the_delay_passes_from_one_platform_to_another():
    calls = (
        _trip(0, (1, 100))
        + _trip(1, (1, 220), (2, 300))
        # Scheduled at platform 2 just after trip 1 would have left it.
        + _trip(2, (2, 520))
    )
    table = Timetable(calls, assumptions=PLAIN)

    late = _by_call(table.simulate(0, 300))

    assert late[2].arrival == 510
    assert late[3].waited == 50


def test_the_same_vehicle_cannot_start_before_it_arrives():
    calls = _trip(0, (1, 100), (2, 200)) + _trip(1, (3, 500), (4, 600))
    table = Timetable(calls, blocks={0: 1}, assumptions=PLAIN)

    late = _by_call(table.simulate(0, 600))

    # It gets in at 800 and needs 120 s to turn round.
    assert late[2].departure == 920
    assert late[3].arrival == 1020


def test_another_vehicle_uses_the_platform_while_the_late_one_is_away():
    calls = _trip(0, (1, 100), (2, 200)) + _trip(1, (3, 150), (2, 260))
    table = Timetable(calls, assumptions=PLAIN)

    assert [entry.call for entry in table.simulate(0, 480)] == [0, 1]


def test_a_vehicle_cannot_pass_the_one_ahead_in_its_lane():
    calls = [
        Call(0, 1, 100, 100),
        Call(0, 2, 200, 200, lane=7),
        Call(1, 3, 250, 250),
        Call(1, 2, 350, 350, lane=7),
    ]
    table = Timetable(calls, assumptions=PLAIN)

    late = _by_call(table.simulate(0, 480))

    assert late[1].arrival == 680
    # A minute behind, though it was due to be 150 s behind.
    assert late[3] == Late(3, 740, 740, 0, queued=390)


def test_vehicles_closer_than_the_headway_on_paper_keep_their_gap():
    calls = [Call(0, 1, 100, 100, lane=7), Call(1, 2, 120, 120, lane=7)]
    table = Timetable(calls, assumptions=PLAIN)

    assert _by_call(table.simulate(0, 0)).keys() <= {0}


def test_no_delay_changes_nothing():
    calls = _trip(0, (1, 100), (2, 200)) + _trip(1, (1, 100), (2, 200))
    table = Timetable(calls, assumptions=PLAIN)

    assert [entry for entry in table.simulate(0, 0) if entry.call != 0] == []


def _everything(table: Timetable, held: int, delay_s: int) -> list[Late]:
    """The plain simulation of every call, to check the shortcut against."""
    needs = [[q for q in (table.previous[i], table.ahead[i]) if q >= 0] for i in range(len(table))]
    unmet = [len(n) for n in needs]
    needed_by: list[list[int]] = [[] for _ in range(len(table))]
    for i, needed in enumerate(needs):
        for q in needed:
            needed_by[q].append(i)
    queue = [(table.arrival[i], table.arrival[i], i, 0) for i, n in enumerate(unmet) if n == 0]
    heapq.heapify(queue)
    done: dict[int, tuple[int, int]] = {}
    busy: dict[int, list[int]] = {}
    late: list[Late] = []

    def when(i: int) -> tuple[int, int]:
        own = table.arrival[i]
        chain, leader = table.previous[i], table.ahead[i]
        if chain >= 0:
            following = table.onward(chain, *done[chain])
            if following is not None:
                own = max(own, following[1])
        ready = own
        if leader >= 0:
            ready = max(ready, table.closest(leader, i, done[leader][0]))
        return ready, ready - own

    while queue:
        ready, _, i, queued = heapq.heappop(queue)
        p = table.platform[i]
        start = ready
        if p != NO_PLATFORM:
            occupants = busy.setdefault(p, [])
            while occupants and occupants[0] <= ready:
                heapq.heappop(occupants)
            if len(occupants) >= table.capacity[p]:
                start = heapq.heappop(occupants)
        left = table.leaves(i, start) + (delay_s if i == held else 0)
        if p != NO_PLATFORM:
            heapq.heappush(busy[p], table.released(start, left))
        done[i] = (start, left)
        if start != table.arrival[i] or left != table.departure[i]:
            late.append(Late(i, start, left, start - ready, queued))
        for j in needed_by[i]:
            unmet[j] -= 1
            if unmet[j] == 0:
                then, behind = when(j)
                heapq.heappush(queue, (then, table.arrival[j], j, behind))
    return late


def _random_timetable(seed: int) -> Timetable:
    rng = random.Random(seed)
    calls: list[Call] = []
    ends: list[int] = []
    for trip in range(60):
        at = rng.randrange(0, 4000)
        for _ in range(rng.randrange(2, 9)):
            stay = rng.choice((0, 0, 0, 60, 240))
            lane = rng.choice((NO_LANE, NO_LANE, 0, 1, 2, 3, 4, 5))
            calls.append(Call(trip, rng.randrange(14), at, at + stay, lane))
            at += stay + rng.randrange(1, 200)
        ends.append(at)
    starts = {c.trip: c.arrival for c in reversed(calls)}
    blocks: dict[int, int] = {}
    taken: set[int] = set()
    for trip, end in enumerate(ends):
        later = [t for t, start in starts.items() if start > end + 60 and t not in taken]
        if later and rng.random() < 0.5:
            blocks[trip] = min(later, key=lambda t: starts[t])
            taken.add(blocks[trip])
    return Timetable(calls, blocks=blocks, assumptions=PLAIN)


def test_simulating_only_what_is_touched_gives_the_same_answer():
    for seed in range(200):
        table = _random_timetable(seed)
        assert _everything(table, 0, 0) == [], f"seed {seed}: the timetable is not its baseline"
        rng = random.Random(seed)
        for _ in range(10):
            held = rng.randrange(len(table))
            delay_s = rng.choice((60, 300, 900, 2400))

            expected = sorted(_everything(table, held, delay_s), key=lambda e: e.call)
            actual = sorted(table.simulate(held, delay_s), key=lambda e: e.call)

            assert actual == expected, f"seed {seed}, call {held}, delay {delay_s}"
