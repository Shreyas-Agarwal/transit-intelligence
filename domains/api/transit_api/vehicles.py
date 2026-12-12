"""Which trips are on the road during a calendar day."""

from __future__ import annotations

from dataclasses import replace

from .compare import match_lines
from .silver import LineKey, Run, Trip

DAY = 24 * 60 * 60


def calendar_day(today: list[Trip], yesterday: list[Trip]) -> list[Trip]:
    """Today's trips, plus those of yesterday's service still running after
    midnight, moved onto today's clock and listed under today's line."""
    late = [trip for trip in yesterday if trip.arrivals and trip.arrivals[-1] >= DAY]
    # An operator id can change overnight at a timetable change (ADR 0019).
    renamed = {old: new for old, new in match_lines(_by_line(late), _by_line(today)) if old and new}
    overnight = [
        replace(
            trip,
            line=renamed.get(trip.line, trip.line),
            arrivals=tuple(t - DAY for t in trip.arrivals),
            departures=tuple(t - DAY for t in trip.departures),
        )
        for trip in late
    ]
    return overnight + today


def _by_line(trips: list[Trip]) -> dict[LineKey, list[Run]]:
    lines: dict[LineKey, list[Run]] = {}
    for trip in trips:
        lines.setdefault(trip.line, []).append(Run(trip.stations, trip.departures))
    return lines
