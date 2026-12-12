"""What changed between the trips of two days (ADR 0019). Plain data in and
out; nothing here reads files or knows about HTTP."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from .silver import LineKey, Run

Status = Literal["added", "removed", "route_changed", "schedule_changed", "unchanged"]
Segment = tuple[str, str]

# Two lines with one number but different operator ids are the same line if this
# share of the smaller one's stations is served by both.
SAME_LINE_OVERLAP = 0.5
# A stop or link belongs to a line's regular route if this share of the line's
# trips that day use it. Rarer ones are depot runs and the like.
REGULAR_SHARE = 0.1


@dataclass(frozen=True)
class LineChange:
    mode: str
    line: str
    old_operator: str | None
    new_operator: str | None
    status: Status
    old_runs: list[Run]
    new_runs: list[Run]
    # Trips that leave their day's regular route.
    old_off_route: int
    new_off_route: int
    # Trips on one day with no identical trip (stops and times) on the other.
    runs_removed: int
    runs_added: int
    # Stops and links of the regular routes.
    stations_lost: set[str]
    stations_gained: set[str]
    segments_lost: set[Segment]
    segments_gained: set[Segment]
    segments_kept: set[Segment]


def _stations(runs: list[Run]) -> set[str]:
    return {station for run in runs for station in run.stations}


def _links(run: Run) -> set[Segment]:
    """Links between consecutive stations, either direction counting as one."""
    return {
        (a, b) if a < b else (b, a)
        for a, b in zip(run.stations, run.stations[1:], strict=False)
        if a != b
    }


@dataclass(frozen=True)
class Route:
    stations: set[str]
    segments: set[Segment]
    off_route: int


def regular_route(runs: list[Run]) -> Route:
    """Where the line normally goes, leaving out what only a few trips do."""
    needed = len(runs) * REGULAR_SHARE
    links = [_links(run) for run in runs]
    stations = Counter(station for run in runs for station in set(run.stations))
    segments = Counter(link for of_run in links for link in of_run)
    regular = {link for link, trips in segments.items() if trips >= needed}
    return Route(
        stations={station for station, trips in stations.items() if trips >= needed},
        segments=regular,
        off_route=sum(not of_run <= regular for of_run in links),
    )


def match_lines(
    old: dict[LineKey, list[Run]], new: dict[LineKey, list[Run]]
) -> list[tuple[LineKey | None, LineKey | None]]:
    """Pairs each line with itself on the other day.

    Operator ids are reissued at timetable changes, so a line missing under its
    own id is paired with a same-numbered line of the same mode that serves much
    the same stations. Buses of two towns sharing a number stay apart.
    """
    pairs: list[tuple[LineKey | None, LineKey | None]] = [(key, key) for key in old if key in new]
    lost = {key: _stations(runs) for key, runs in old.items() if key not in new}
    gained = {key: _stations(runs) for key, runs in new.items() if key not in old}

    candidates = []
    for a, a_stations in lost.items():
        for b, b_stations in gained.items():
            if a[:2] != b[:2]:
                continue
            smaller = min(len(a_stations), len(b_stations))
            overlap = len(a_stations & b_stations) / smaller if smaller else 0.0
            if overlap >= SAME_LINE_OVERLAP:
                candidates.append((overlap, a, b))
    for _, a, b in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        if a in lost and b in gained:
            pairs.append((a, b))
            del lost[a], gained[b]

    pairs += [(key, None) for key in lost]
    pairs += [(None, key) for key in gained]
    return pairs


def _change(
    old_key: LineKey | None, new_key: LineKey | None, old: list[Run], new: list[Run]
) -> LineChange:
    key = new_key or old_key
    assert key is not None
    before, after = regular_route(old), regular_route(new)
    old_count, new_count = Counter(old), Counter(new)
    removed = sum((old_count - new_count).values())
    added = sum((new_count - old_count).values())

    status: Status
    if old_key is None:
        status = "added"
    elif new_key is None:
        status = "removed"
    elif before.stations != after.stations or before.segments != after.segments:
        status = "route_changed"
    elif removed or added:
        status = "schedule_changed"
    else:
        status = "unchanged"

    return LineChange(
        mode=key[0],
        line=key[1],
        old_operator=old_key[2] if old_key else None,
        new_operator=new_key[2] if new_key else None,
        status=status,
        old_runs=old,
        new_runs=new,
        old_off_route=before.off_route,
        new_off_route=after.off_route,
        runs_removed=removed,
        runs_added=added,
        stations_lost=before.stations - after.stations,
        stations_gained=after.stations - before.stations,
        segments_lost=before.segments - after.segments,
        segments_gained=after.segments - before.segments,
        segments_kept=before.segments & after.segments,
    )


def compare_days(old: dict[LineKey, list[Run]], new: dict[LineKey, list[Run]]) -> list[LineChange]:
    changes = [
        _change(a, b, old[a] if a else [], new[b] if b else []) for a, b in match_lines(old, new)
    ]
    return sorted(changes, key=lambda c: (c.mode, _natural(c.line), c.line))


def _natural(line: str) -> tuple[str, int]:
    """Sorts `S3` before `S12` and `4` before `31`."""
    letters = line.rstrip("0123456789")
    digits = line[len(letters) :]
    return letters, int(digits) if digits else 0
