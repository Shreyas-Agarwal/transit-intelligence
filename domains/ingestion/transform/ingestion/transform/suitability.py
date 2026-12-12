"""Suitability by use (ADR 0016 section 7).

Accepting a snapshot says its data can be trusted as far as the diagnostics
describe; it does not say it fits every purpose. Each use gets `suitable`,
`degraded` or `unsuitable`, with the reasons. The verdict weighs what the
defects *touch* in the region, not only how many there are.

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
# Share of a station's regional stop events in broken trips above which its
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
class RegionFacts:
    """What the defects touch inside the region."""

    broken_trip_share: float = 0.0
    incomplete_service_trips: int = 0
    untimed_event_share: float = 0.0
    unresolved_event_share: float = 0.0
    # Stations whose topology can't be relied on.
    defective_stations: frozenset[str] = field(default_factory=frozenset)


def region_facts(artifacts: dict[str, pl.DataFrame]) -> RegionFacts:
    """Measured on the marked Silver artifacts (`reliability.mark_relationships`)."""
    trips, stop_times, stops = artifacts["trips"], artifacts["stop_times"], artifacts["stops"]
    facts = RegionFacts()
    if "sequence_state" in trips.columns and trips.height:
        facts.broken_trip_share = float((trips["sequence_state"] == "broken").mean())  # pyright: ignore[reportArgumentType]
    if "calendar_state" in trips.columns:
        facts.incomplete_service_trips = int((trips["calendar_state"] == "incomplete").sum())

    if stop_times.height:
        times = [c for c in ("arrival_secs", "departure_secs") if c in stop_times.columns]
        facts.untimed_event_share = (
            float(stop_times.select(pl.any_horizontal(pl.col(times).is_null()).mean()).item())
            if len(times) == 2
            else 1.0
        )
        states = [c for c in ("stop_id_state", "trip_id_state") if c in stop_times.columns]
        if states:
            facts.unresolved_event_share = float(
                stop_times.select(
                    pl.any_horizontal(pl.col(states).cast(pl.String) != "resolved").mean()
                ).item()
            )

    unlocated = stops.filter(pl.col("location_state") != "ok")["station_id"]
    broken = trips.filter(pl.col("sequence_state") == "broken")["trip_id"].implode()
    hit: list[str] = []
    if len(broken.explode(empty_as_null=False)):
        hit = (
            stop_times.lazy()
            .select("trip_id", "stop_id")
            .join(stops.lazy().select("stop_id", "station_id"), on="stop_id")
            .group_by("station_id")
            .agg(pl.col("trip_id").is_in(broken).mean().alias("share"))
            .filter(pl.col("share") > STATION_DEFECT_SHARE)
            .collect(engine="streaming")["station_id"]
            .to_list()
        )
    facts.defective_stations = frozenset([*unlocated.to_list(), *hit])
    return facts


def critical_stations(graph: TransitGraph) -> tuple[set[str], set[str]]:
    """`(hubs, bridges)`: the busiest stations, and those whose removal
    disconnects the network (riding edges plus walking transfers)."""
    metrics = graph.node_metrics.sort(
        [pl.col("strength_in") + pl.col("strength_out"), pl.col("station_id")],
        descending=[True, False],
    )
    hubs = set(metrics.head(HUB_COUNT)["station_id"])
    links = [
        pair
        for frame in (graph.edges, graph.transfer_edges)
        for pair in frame.select("source_station_id", "target_station_id").iter_rows()
    ]
    return hubs, articulation_points(links)


def assess(
    checks: list[Check], facts: RegionFacts, graph: TransitGraph | None
) -> dict[str, dict[str, object]]:
    """Status and reasons for every use. `graph` is None when it couldn't be built."""
    blocking: dict[str, list[str]] = {use: [] for use in USES}

    hubs, bridges = critical_stations(graph) if graph else (set(), set())
    bad_hubs = sorted(hubs & facts.defective_stations)
    bad_bridges = sorted(bridges & facts.defective_stations)

    network = blocking["network_construction"]
    if graph is None:
        network.append("region.graph_build_failed")
    if bad_hubs:
        network.append(f"region.hub_affected: {', '.join(bad_hubs)}")
    if facts.broken_trip_share > BROKEN_TRIP_SHARE:
        network.append(f"region.broken_trip_share={facts.broken_trip_share:.4%}")

    # What needs a network inherits whatever stops one being built.
    blocking["journey_planning"] += network
    blocking["cascading_failure_simulation"] += network

    if facts.incomplete_service_trips:
        blocking["journey_planning"].append(
            f"region.incomplete_calendar_trips={facts.incomplete_service_trips}"
        )
    if any(c.check_id == "trips.calendar.absent" for c in checks):
        blocking["journey_planning"].append("trips.calendar.absent")
    if facts.untimed_event_share > UNTIMED_EVENT_SHARE:
        blocking["reliability_analysis"].append(
            f"region.untimed_event_share={facts.untimed_event_share:.4%}"
        )
    if bad_bridges:
        blocking["cascading_failure_simulation"].append(
            f"region.bridge_affected: {', '.join(bad_bridges)}"
        )
    if facts.unresolved_event_share > UNRESOLVED_EVENT_SHARE:
        blocking["realtime_propagation"].append(
            f"region.unresolved_event_share={facts.unresolved_event_share:.4%}"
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
