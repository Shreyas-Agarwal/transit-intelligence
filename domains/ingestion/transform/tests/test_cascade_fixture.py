"""The cases the browser's copy of the cascade is tested against.

`fixtures/cascade.json` is read by `domains/web` as well, so that the two
simulations cannot drift apart. After changing the rules, write it again with
`uv run python -m tests.test_cascade_fixture`.
"""

from __future__ import annotations

import json
import random
from dataclasses import asdict
from pathlib import Path

from ingestion.transform.cascade import NO_LANE, NO_PLATFORM, Assumptions, Call, Timetable

FIXTURE = Path(__file__).parent / "fixtures" / "cascade.json"
ASSUMPTIONS = Assumptions()


def _timetable(seed: int) -> tuple[list[list[int]], list[list[int]]]:
    """A small crowded timetable: `[trip, platform, arrival, departure, lane]` per
    call, and `[trip, next trip]` blocks."""
    rng = random.Random(seed)
    calls: list[list[int]] = []
    spans: list[tuple[int, int]] = []
    for trip in range(24):
        at = start = end = rng.randrange(0, 1800)
        for stop in range(rng.randrange(2, 8)):
            stay = rng.choice((0, 0, 0, 60, 240))
            platform = rng.choice((NO_PLATFORM, *range(9)))
            lane = rng.choice((NO_LANE, 0, 1, 2, 3)) if stop else NO_LANE
            calls.append([trip, platform, at, at + stay, lane])
            end = at + stay
            at = end + rng.randrange(1, 200)
        spans.append((start, end))
    blocks: list[list[int]] = []
    taken: set[int] = set()
    for trip, (_, end) in enumerate(spans):
        later = [t for t, (start, _) in enumerate(spans) if start > end + 60 and t not in taken]
        if later and rng.random() < 0.6:
            following = min(later, key=lambda t: spans[t][0])
            blocks.append([trip, following])
            taken.add(following)
    return calls, blocks


def build() -> dict:
    timetables = []
    for seed in range(10):
        calls, blocks = _timetable(seed)
        table = Timetable(
            [Call(*c) for c in calls], blocks={a: b for a, b in blocks}, assumptions=ASSUMPTIONS
        )
        rng = random.Random(seed)
        cases = []
        for _ in range(12):
            held = rng.randrange(len(calls))
            delay_s = rng.choice((60, 180, 480, 1800))
            late = sorted(table.simulate(held, delay_s), key=lambda e: e.call)
            cases.append(
                {
                    "held": held,
                    "delay_s": delay_s,
                    "late": [[e.call, e.arrival, e.departure, e.waited, e.queued] for e in late],
                }
            )
        timetables.append({"calls": calls, "blocks": blocks, "cases": cases})
    return {"assumptions": asdict(ASSUMPTIONS), "timetables": timetables}


def test_the_shared_cases_are_what_the_simulation_does():
    assert json.loads(FIXTURE.read_text()) == build()


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(build(), separators=(",", ":")) + "\n")
