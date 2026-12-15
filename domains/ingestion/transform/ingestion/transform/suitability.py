"""Suitability by use (ADR 0016 section 7).

Accepting a snapshot says its data can be trusted as far as the diagnostics
describe; it does not say it fits every purpose. Each use gets `suitable`,
`degraded` or `unsuitable`, with the reasons. The verdict weighs what the
defects *touch* in the network, not only how many there are.

It covers defects the pipeline can detect. It cannot tell that the publisher
left a trip out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from .analytics import articulation_points
from .graph import TransitGraph
from .reliability import Check, Severity

HUB_COUNT = 50
# Share of a station's stop events in broken trips above which its
# topology can't be relied on.
STATION_DEFECT_SHARE = 0.001
BROKEN_TRIP_SHARE = 0.001
UNTIMED_EVENT_SHARE = 0.005
UNRESOLVED_EVENT_SHARE = 0.001

USES = (
    "network_construction",
    "journey_planning",
    "reliability_analysis",
    "cascading_failure_simulation",
    "realtime_propagation",
)
# Uses that have no consumer yet, so their rules are untested against one.
PROVISIONAL = ("reliability_analysis", "cascading_failure_simulation", "realtime_propagation")

_LOCATIONS = ("stops.stop_lat", "stops.stop_lon", "stops.stop_id")
_EVENT_REFERENCES = ("stop_times.stop_id", "stop_times.trip_id", "trips.trip_id")
_TOPOLOGY = (*_LOCATIONS, *_EVENT_REFERENCES, "stop_times.stop_sequence", "trips.route_id")
_TIMES = ("stop_times.arrival_time", "stop_times.departure_time")
_CALENDAR = ("calendar.", "calendar_dates.", "trips.service_id", "trips.calendar")
# use -> check id prefixes that degrade it
RELEVANT: dict[str, tuple[str, ...]] = {
    "network_construction": _TOPOLOGY,
    "journey_planning": (*_TOPOLOGY, *_TIMES, *_CALENDAR, "transfers.", "frequencies."),
    "reliability_analysis": (*_TIMES, *_CALENDAR, "trips.trip_id", "routes.route_id"),
    "cascading_failure_simulation": (*_TOPOLOGY, "transfers."),
    "realtime_propagation": (*_EVENT_REFERENCES, *_TIMES, "stops.stop_id"),
}


@dataclass
class NetworkFacts:
    """What the defects touch in the network."""

    broken_trip_share: float = 0.0
    incomplete_service_trips: int = 0
    untimed_event_share: float = 0.0
    unresolved_event_share: float = 0.0
    # Stations whose topology can't be relied on.
    defective_stations: frozenset[str] = field(default_factory=frozenset)


class FactsCollector:
    """Measures `NetworkFacts` over `stop_times` a bucket at a time (`add`), then settles it
    against the whole `trips` and `stops` tables (`finish`)."""

    def __init__(self, stops: pl.DataFrame, broken_trip_ids: pl.DataFrame) -> None:
        self._station_of = stops.select("stop_id", "station_id")
        self._broken = broken_trip_ids["trip_id"].implode()
        self._events = 0
        self._untimed = 0
        self._unresolved = 0
        self._times_present = True
        self._per_station: list[pl.DataFrame] = []
        self._trips = pl.DataFrame()

    def add(self, rows: pl.DataFrame) -> None:
        """One marked `stop_times` bucket (`reliability.mark_frame`)."""
        self._events += rows.height
        times = [c for c in ("arrival_secs", "departure_secs") if c in rows.columns]
        if len(times) == 2:
            self._untimed += int(
                rows.select(pl.any_horizontal(pl.col(times).is_null()).sum()).item()
            )
        else:
            self._times_present = False
        states = [c for c in ("stop_id_state", "trip_id_state") if c in rows.columns]
        if states:
            self._unresolved += int(
                rows.select(
                    pl.any_horizontal(pl.col(states).cast(pl.String) != "resolved").sum()
                ).item()
            )
        self._per_station.append(
            rows.lazy()
            .select("trip_id", "stop_id")
            .join(self._station_of.lazy(), on="stop_id")
            .group_by("station_id")
            .agg(
                pl.len().alias("events"),
                pl.col("trip_id").is_in(self._broken).sum().alias("broken_events"),
            )
            .collect(engine="streaming")
        )

    def set_trips(self, trip_states: pl.DataFrame) -> None:
        """The `sequence_state` / `calendar_state` columns of the marked `trips`."""
        self._trips = trip_states

    def finish(self, stops: pl.DataFrame) -> NetworkFacts:
        trips = self._trips
        facts = NetworkFacts()
        if "sequence_state" in trips.columns and trips.height:
            facts.broken_trip_share = float((trips["sequence_state"] == "broken").mean())  # pyright: ignore[reportArgumentType]
        if "calendar_state" in trips.columns:
            facts.incomplete_service_trips = int((trips["calendar_state"] == "incomplete").sum())
        if self._events:
            facts.untimed_event_share = self._untimed / self._events if self._times_present else 1.0
            facts.unresolved_event_share = self._unresolved / self._events

        unlocated = stops.filter(pl.col("location_state") != "ok")["station_id"].to_list()
        hit: list[str] = []
        if self._per_station:
            hit = (
                pl.concat(self._per_station)
                .group_by("station_id")
                .agg(pl.col("events").sum(), pl.col("broken_events").sum())
                .filter(pl.col("broken_events") / pl.col("events") > STATION_DEFECT_SHARE)[
                    "station_id"
                ]
                .to_list()
            )
        facts.defective_stations = frozenset([*unlocated, *hit])
        return facts


def critical_stations(
    graph: TransitGraph, within: frozenset[str] | None = None
) -> tuple[set[str], set[str]]:
    """`(hubs, bridges)`: the busiest stations, and those whose removal
    disconnects the network (riding edges plus walking transfers). `within` limits both
    to a city's own stations; the stations beyond its boundary are not its hubs."""
    metrics = graph.node_metrics
    if within is not None:
        metrics = metrics.filter(pl.col("station_id").is_in(list(within)))
    metrics = metrics.sort(
        [pl.col("strength_in") + pl.col("strength_out"), pl.col("station_id")],
        descending=[True, False],
    )
    hubs = set(metrics.head(HUB_COUNT)["station_id"])
    links = [
        pair
        for frame in (graph.edges, graph.transfer_edges)
        for pair in frame.select("source_station_id", "target_station_id").iter_rows()
    ]
    bridges = articulation_points(links)
    return hubs, bridges if within is None else bridges & within


def assess(
    checks: list[Check],
    facts: NetworkFacts,
    graph: TransitGraph | None,
    within: frozenset[str] | None = None,
) -> dict[str, dict[str, object]]:
    """Status and reasons for every use. `graph` is None when it couldn't be built.
    `within` judges a city: only its own stations count as hubs and bridges."""
    blocking: dict[str, list[str]] = {use: [] for use in USES}

    hubs, bridges = critical_stations(graph, within) if graph else (set(), set())
    bad_hubs = sorted(hubs & facts.defective_stations)
    bad_bridges = sorted(bridges & facts.defective_stations)

    network = blocking["network_construction"]
    if graph is None:
        network.append("network.graph_build_failed")
    if bad_hubs:
        network.append(f"network.hub_affected: {', '.join(bad_hubs)}")
    if facts.broken_trip_share > BROKEN_TRIP_SHARE:
        network.append(f"network.broken_trip_share={facts.broken_trip_share:.4%}")

    # What needs a network inherits whatever stops one being built.
    blocking["journey_planning"] += network
    blocking["cascading_failure_simulation"] += network

    if facts.incomplete_service_trips:
        blocking["journey_planning"].append(
            f"network.incomplete_calendar_trips={facts.incomplete_service_trips}"
        )
    if any(c.check_id == "trips.calendar.absent" for c in checks):
        blocking["journey_planning"].append("trips.calendar.absent")
    if facts.untimed_event_share > UNTIMED_EVENT_SHARE:
        blocking["reliability_analysis"].append(
            f"network.untimed_event_share={facts.untimed_event_share:.4%}"
        )
    if bad_bridges:
        blocking["cascading_failure_simulation"].append(
            f"network.bridge_affected: {', '.join(bad_bridges)}"
        )
    if facts.unresolved_event_share > UNRESOLVED_EVENT_SHARE:
        blocking["realtime_propagation"].append(
            f"network.unresolved_event_share={facts.unresolved_event_share:.4%}"
        )

    out: dict[str, dict[str, object]] = {}
    for use in USES:
        defects = [
            c.check_id
            for c in checks
            if c.severity != Severity.INFO and c.check_id.startswith(RELEVANT[use])
        ]
        reasons = [*blocking[use], *defects]
        out[use] = {
            "status": "unsuitable" if blocking[use] else "degraded" if defects else "suitable",
            "reasons": reasons,
            "provisional": use in PROVISIONAL,
        }
    return out
