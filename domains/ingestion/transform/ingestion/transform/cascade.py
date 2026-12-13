"""Delay cascades on the scheduled timetable.

One trip is held at one stop, and the question is who else runs late because of
it. A delay reaches another vehicle in three ways only:

* **queue**: vehicles that share a lane, a stretch between two stops where one
  cannot pass another, reach its end in the scheduled order. The caller says
  which calls share a lane;
* **platform**: a platform holds as many vehicles as the timetable itself ever
  puts there at once, so a late vehicle can keep the next one waiting outside;
* **block**: where the feed says one vehicle runs two trips, the second cannot
  leave before the first has arrived.

A late vehicle runs between stops in the scheduled time, and wins back time only
where the timetable has it standing longer than the assumed minimum. Outside a
lane, a vehicle that is free to go passes a late one: the platform stays open
until the late one gets there. There is no track, signalling or demand here.

With no delay injected nothing waits: the timetable is its own baseline. So only
what a delay touches is simulated; a platform is taken over from the schedule
when a late vehicle reaches it and handed back once it is free of them.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

NO_PLATFORM = -1
NO_LANE = -1


@dataclass(frozen=True)
class Assumptions:
    """What the feed does not say, in seconds."""

    # How long a vehicle keeps a platform at the least.
    occupancy_s: int = 30
    # Time after it has left before the next one can pull in.
    clearance_s: int = 30
    # The shortest stop, and the shortest layover between two trips of a block.
    min_dwell_s: int = 30
    min_layover_s: int = 120
    # The closest one vehicle follows another in a lane, unless the timetable
    # itself has them closer.
    headway_s: int = 60


@dataclass(frozen=True)
class Call:
    """One scheduled stop. `platform` is `NO_PLATFORM` where conflicts are ignored."""

    trip: int
    platform: int
    arrival: int
    departure: int
    # The stretch that ends at this stop, or `NO_LANE` where vehicles may pass.
    lane: int = NO_LANE


@dataclass(frozen=True)
class Late:
    """A call that did not happen as scheduled."""

    call: int
    arrival: int
    departure: int
    # Time spent waiting outside for the platform.
    waited: int
    # Time lost behind the vehicle ahead in the lane.
    queued: int = 0


def released(start: int, departure: int, assumptions: Assumptions) -> int:
    return max(departure, start + assumptions.occupancy_s) + assumptions.clearance_s


def most_at_once(stays: Iterable[tuple[int, int]], assumptions: Assumptions) -> int:
    """The most vehicles one platform has at a time, given `(arrival, departure)`
    of the calls there in order of arrival."""
    busy: list[int] = []
    peak = 0
    for arrival, departure in stays:
        while busy and busy[0] <= arrival:
            heapq.heappop(busy)
        heapq.heappush(busy, released(arrival, departure, assumptions))
        peak = max(peak, len(busy))
    return peak


class Timetable:
    """The scheduled calls, sorted by trip and then by order within the trip.

    `blocks` maps a trip to the trip the same vehicle runs next. A platform holds
    as many vehicles as these calls put there at once, or `capacity` says if
    that is more: the calls of a few hours need not show all a platform takes.
    """

    def __init__(
        self,
        calls: Sequence[Call],
        blocks: dict[int, int] | None = None,
        assumptions: Assumptions | None = None,
        capacity: dict[int, int] | None = None,
    ) -> None:
        self.assumptions = assumptions or Assumptions()
        self.trip = [c.trip for c in calls]
        self.platform = [c.platform for c in calls]
        self.arrival = [c.arrival for c in calls]
        self.departure = [c.departure for c in calls]

        first: dict[int, int] = {}
        last: dict[int, int] = {}
        for i, call in enumerate(calls):
            first.setdefault(call.trip, i)
            last[call.trip] = i

        # A block whose trips overlap on paper is not the same vehicle in order.
        self.successor = {
            last[trip]: first[following]
            for trip, following in (blocks or {}).items()
            if trip in last
            and following in first
            and calls[first[following]].departure >= calls[last[trip]].arrival
        }
        # The vehicle of a second trip is still on its first one until then, so
        # it takes its first platform at departure.
        for i in self.successor.values():
            self.arrival[i] = self.departure[i]

        # The call before this one for the same vehicle.
        self.previous = [-1] * len(calls)
        for i in range(1, len(calls)):
            if calls[i - 1].trip == calls[i].trip:
                self.previous[i] = i - 1
        for i, following in self.successor.items():
            self.previous[following] = i

        # The vehicle ahead in the lane. Vehicles due at the same second have no
        # order between them.
        self.ahead = [-1] * len(calls)
        self.behind: list[list[int]] = [[] for _ in calls]
        lanes: dict[int, list[int]] = {}
        for i, call in enumerate(calls):
            if call.lane != NO_LANE:
                lanes.setdefault(call.lane, []).append(i)
        for indices in lanes.values():
            indices.sort(key=lambda i: (self.arrival[i], i))
            leader = latest = -1
            for i in indices:
                if latest >= 0 and self.arrival[latest] < self.arrival[i]:
                    leader = latest
                if leader >= 0:
                    self.ahead[i] = leader
                    self.behind[leader].append(i)
                latest = i

        self.order: dict[int, list[int]] = {}
        for i, call in enumerate(calls):
            if call.platform != NO_PLATFORM:
                self.order.setdefault(call.platform, []).append(i)
        self.position = [0] * len(calls)
        self.capacity: dict[int, int] = {}
        for platform, indices in self.order.items():
            indices.sort(key=lambda i: (self.arrival[i], i))
            for rank, i in enumerate(indices):
                self.position[i] = rank
            stays = [(self.arrival[i], self.departure[i]) for i in indices]
            self.capacity[platform] = max(
                most_at_once(stays, self.assumptions), (capacity or {}).get(platform, 0)
            )
        # No stop keeps a platform longer than this.
        self.longest_stay = max(
            (self.released(a, d) - a for a, d in zip(self.arrival, self.departure, strict=True)),
            default=0,
        )

    def __len__(self) -> int:
        return len(self.trip)

    def released(self, start: int, departure: int) -> int:
        """When a platform taken at `start` is free for the next vehicle."""
        return released(start, departure, self.assumptions)

    def leaves(self, i: int, start: int) -> int:
        """When a vehicle that took call `i` at `start` is ready to go."""
        stay = self.departure[i] - self.arrival[i]
        return max(self.departure[i], start + min(stay, self.assumptions.min_dwell_s))

    def onward(self, i: int, start: int, left: int) -> tuple[int, int] | None:
        """The call that runs late after call `i`, and when the vehicle gets there."""
        following = i + 1
        if following < len(self) and self.trip[following] == self.trip[i]:
            if left > self.departure[i]:
                return following, left + self.arrival[following] - self.departure[i]
            return None
        following = self.successor.get(i)
        if following is None:
            return None
        layover = self.departure[following] - self.arrival[i]
        free_to_go = start + min(layover, self.assumptions.min_layover_s)
        if free_to_go <= self.departure[following]:
            return None
        return following, free_to_go

    def closest(self, leader: int, i: int, leader_start: int) -> int:
        """The earliest call `i` can arrive behind `leader`."""
        scheduled = self.arrival[i] - self.arrival[leader]
        return leader_start + min(self.assumptions.headway_s, scheduled)

    def held_up(self, i: int, start: int, left: int) -> list[tuple[int, int]]:
        """The calls that run late after call `i`, and the earliest each can arrive."""
        following = self.onward(i, start, left)
        held = [] if following is None else [following]
        for j in self.behind[i]:
            earliest = self.closest(i, j, start)
            if earliest > self.arrival[j]:
                held.append((j, earliest))
        return held

    def simulate(self, held: int, delay_s: int) -> list[Late]:
        """Every call that changes when the departure of call `held` is `delay_s` late."""
        arrival, departure, platform = self.arrival, self.departure, self.platform
        previous, ahead = self.previous, self.ahead
        # (ready, scheduled arrival, call, is this an on-time vehicle of the schedule)
        queue: list[tuple[int, int, int, bool]] = []
        # Calls known to run late, with the earliest they can arrive.
        off_schedule: dict[int, int] = {}
        done: dict[int, tuple[int, int]] = {}
        waiting: dict[int, list[tuple[int, int, int, bool]]] = {}
        # Platforms taken over: when each occupant leaves, and until when they
        # can differ from the timetable. While one is being read from the
        # schedule, its next on-time vehicle is in the queue.
        busy: dict[int, list[int]] = {}
        dirty_until: dict[int, int] = {}
        reading: set[int] = set()
        stopped_at: dict[int, int] = {}
        late: list[Late] = []

        def foresee(i: int, earliest: int) -> None:
            # A late vehicle is not at its later stops on time either, nor is
            # one stuck behind it. Say so now, before the schedule of those
            # platforms is read past them. Waiting only adds to this.
            found = [(i, earliest)]
            while found:
                i, earliest = found.pop()
                known = off_schedule.get(i)
                if known is not None and earliest <= known:
                    continue
                if known is None:
                    heapq.heappush(queue, (arrival[i], arrival[i], i, False))
                off_schedule[i] = earliest
                left = self.leaves(i, earliest) + (delay_s if i == held else 0)
                found.extend(self.held_up(i, earliest, left))

        def follow_schedule(p: int, rank: int) -> None:
            order = self.order[p]
            while rank < len(order) and order[rank] in off_schedule:
                rank += 1
            if rank < len(order) and arrival[order[rank]] < dirty_until[p]:
                i = order[rank]
                heapq.heappush(queue, (arrival[i], arrival[i], i, True))
            else:
                reading.discard(p)
                stopped_at[p] = rank

        def take_over(p: int, key: tuple[int, int, int]) -> int:
            """Fill a platform from the schedule; returns where to carry on from."""
            order = self.order[p]
            ready = key[0]
            low, high = 0, len(order)
            while low < high:
                middle = (low + high) // 2
                i = order[middle]
                if (arrival[i], arrival[i], i) < key:
                    low = middle + 1
                else:
                    high = middle
            occupants = []
            for rank in range(low - 1, -1, -1):
                i = order[rank]
                if arrival[i] < ready - self.longest_stay:
                    break
                free = self.released(arrival[i], departure[i])
                if free > ready and i not in off_schedule:
                    occupants.append(free)
            heapq.heapify(occupants)
            busy[p] = occupants
            dirty_until[p] = ready
            return low

        foresee(held, arrival[held])

        while queue:
            event = heapq.heappop(queue)
            ready, scheduled_arrival, i, on_time = event
            chain, leader = previous[i], ahead[i]
            queued = 0
            if on_time:
                if i in off_schedule:
                    follow_schedule(platform[i], self.position[i] + 1)
                    continue
            else:
                # Wait until whatever this call depends on has happened.
                pending = next(
                    (q for q in (chain, leader) if q in off_schedule and q not in done), None
                )
                if pending is not None:
                    waiting.setdefault(pending, []).append(event)
                    continue
                own = arrival[i]
                if chain in done:
                    following = self.onward(chain, *done[chain])
                    if following is not None:
                        own = max(own, following[1])
                required = own
                if leader in done:
                    required = max(required, self.closest(leader, i, done[leader][0]))
                if required > ready:
                    heapq.heappush(queue, (required, scheduled_arrival, i, False))
                    continue
                queued = required - own
            p = platform[i]
            if on_time and i in off_schedule:
                follow_schedule(p, self.position[i] + 1)
                continue

            start = ready
            resume = None
            if p != NO_PLATFORM:
                if p not in reading and not on_time:
                    # A late vehicle still standing there is not in the
                    # schedule, so keep what is known until it has gone.
                    if ready < dirty_until.get(p, 0):
                        resume = stopped_at[p]
                    else:
                        resume = take_over(p, (ready, scheduled_arrival, i))
                    reading.add(p)
                occupants = busy[p]
                while occupants and occupants[0] <= ready:
                    heapq.heappop(occupants)
                if len(occupants) >= self.capacity[p]:
                    start = heapq.heappop(occupants)

            left = self.leaves(i, start) + (delay_s if i == held else 0)
            differs = start != arrival[i] or left != departure[i]

            if p != NO_PLATFORM:
                free = self.released(start, left)
                heapq.heappush(busy[p], free)
                if differs:
                    dirty_until[p] = max(dirty_until[p], free)

            if differs:
                late.append(Late(i, start, left, start - ready, queued))
                done[i] = (start, left)
                for j, earliest in self.held_up(i, start, left):
                    foresee(j, earliest)
                for parked in waiting.pop(i, ()):
                    heapq.heappush(queue, parked)

            if p != NO_PLATFORM:
                if on_time:
                    follow_schedule(p, self.position[i] + 1)
                elif resume is not None:
                    follow_schedule(p, resume)

        return late
