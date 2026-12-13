"""Static vulnerability of the station graph: what a closure cuts off.

Degree and betweenness say which stations are central. This says which ones
leave others with no way through when they close, for each day type, time band
and walking limit.

A *link* is an unordered pair of stations. It rides in a context when the pair
averages at least one trip per day, in either direction, in that day type and
band. A walk joins two stations in every context: the feed's transfers always,
and straight-line walks up to the walking limit. Closing a station removes its
links; a train that passes it without stopping is a different link and stays.

The network is judged on its largest connected part. What no longer reaches the
largest remainder of that part after a closure is *cut off*. Only closures that
cut off a station inside the region are reported.

Nothing here knows which region it is looking at: the caller says which stations
are inside it.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import polars as pl

from .analytics import articulation_points
from .geometry import haversine_m
from .graph import BANDS

# Zero is the feed's transfers only.
WALK_LIMITS_M: tuple[int, ...] = (0, 250, 400)
ALL_DAY = "all"
# The day types the site offers, with the ISO weekdays each averages over.
DAY_TYPES: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("weekdays", (1, 2, 3, 4, 5)),
    ("saturday", (6,)),
    ("sunday", (7,)),
)
MIN_TRIPS_PER_DAY = 1.0
# A straight line is shorter than the streets; 1.2 m/s is an ordinary walk.
WALK_DETOUR = 1.3
WALK_SPEED_M_S = 1.2
_METRES_PER_DEGREE = 111_195.0

Link = tuple[int, int]

CONTEXT_SCHEMA: dict[str, pl.DataType] = {
    "day": pl.String(),
    "band": pl.String(),
    "walk_m": pl.Int32(),
    "stations": pl.UInt32(),
    "links": pl.UInt32(),
    "station_cuts": pl.UInt32(),
    "link_cuts": pl.UInt32(),
    "departures": pl.Float64(),
    "departures_behind": pl.Float64(),
}

CUT_SCHEMA: dict[str, pl.DataType] = {
    "day": pl.String(),
    "band": pl.String(),
    "walk_m": pl.Int32(),
    "kind": pl.String(),
    "station_key": pl.Int64(),
    "other_station_key": pl.Int64(),
    "stations_cut": pl.UInt32(),
    "departures_cut": pl.Float64(),
    "has_outside": pl.Boolean(),
    "cut_station_keys": pl.List(pl.Int64()),
}


@dataclass(frozen=True)
class Cut:
    """One closure and what it cuts off. `link` is set for a link closure."""

    station: int
    link: int | None
    cut: tuple[int, ...]


@dataclass(frozen=True)
class Cuts:
    stations: int
    links: int
    station_cuts: list[Cut]
    link_cuts: list[Cut]


def link(a: int, b: int) -> Link:
    return (a, b) if a <= b else (b, a)


def _component(adj: dict[int, set[int]], start: int, todo: set[int], closed: Link | None) -> list:
    """Takes `start`'s connected part out of `todo`, not crossing `closed`."""
    todo.discard(start)
    part, stack = [start], [start]
    while stack:
        v = stack.pop()
        for w in adj[v]:
            if w in todo and (closed is None or link(v, w) != closed):
                todo.remove(w)
                part.append(w)
                stack.append(w)
    return part


def components(
    adj: dict[int, set[int]], without: int | None = None, closed: Link | None = None
) -> list[list[int]]:
    """Connected parts, largest first; equal sizes by their lowest station."""
    todo = set(adj)
    todo.discard(without)  # type: ignore[arg-type]
    parts = []
    for start in sorted(adj):
        if start in todo:
            parts.append(_component(adj, start, todo, closed))
    return sorted(parts, key=lambda p: (-len(p), min(p)))


def find_cuts(rides: Iterable[Link], walks: Iterable[Link], inside: set[int]) -> Cuts:
    """Every station and ride link whose closure cuts off a station in `inside`.

    A walk only joins stations that something rides to; a pair that can also be
    walked is never a link cut, and walking itself does not close."""
    rides = {link(a, b) for a, b in rides if a != b}
    adj: dict[int, set[int]] = {}
    for a, b in rides:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    walked = {link(a, b) for a, b in walks if a != b and a in adj and b in adj}
    for a, b in walked:
        adj[a].add(b)
        adj[b].add(a)
    if not adj:
        return Cuts(0, 0, [], [])

    main = set(components(adj)[0])
    adj = {v: adj[v] for v in main}
    main_rides = sorted((a, b) for a, b in rides if a in main)
    candidates = articulation_points([(a, b) for a in adj for b in adj[a] if a < b])

    def lost(parts: list[list[int]]) -> tuple[int, ...] | None:
        cut = tuple(sorted(v for part in parts[1:] for v in part))
        return cut if any(v in inside for v in cut) else None

    station_cuts = []
    for station in sorted(candidates):
        cut = lost(components(adj, without=station))
        if cut:
            station_cuts.append(Cut(station, None, cut))

    link_cuts = []
    for a, b in main_rides:
        # A link can only be the one way across if each end is a dead end or a cut station.
        if (a, b) in walked or not all(v in candidates or len(adj[v]) == 1 for v in (a, b)):
            continue
        cut = lost(components(adj, closed=(a, b)))
        if cut:
            link_cuts.append(Cut(a, b, cut))

    return Cuts(len(main), len(main_rides), station_cuts, link_cuts)


def walk_links(
    nodes: pl.DataFrame, transfers: pl.DataFrame, max_m: int = max(WALK_LIMITS_M)
) -> pl.DataFrame:
    """One row per pair of stations that can be walked between: every transfer
    in the feed, and every pair up to `max_m` apart in a straight line.
    `walk_s` is the feed's minimum transfer time where it gives one, else an
    estimate from the distance."""
    points = nodes.select("station_key", "station_lat", "station_lon").drop_nulls()
    # Cells at least `max_m` wide, so a pair in reach is in the same or a neighbouring cell.
    lat_size = max_m / _METRES_PER_DEGREE
    widest = max((abs(v) for v in points["station_lat"]), default=0.0)
    lon_size = lat_size / max(math.cos(math.radians(widest)), 0.01)
    cells = points.with_columns(
        (pl.col("station_lat") / lat_size).floor().cast(pl.Int64).alias("_y"),
        (pl.col("station_lon") / lon_size).floor().cast(pl.Int64).alias("_x"),
    )
    around = pl.DataFrame({"_dy": [y for y in (-1, 0, 1) for _ in range(3)], "_dx": [-1, 0, 1] * 3})
    near = (
        cells.join(around, how="cross")
        .with_columns(pl.col("_y") + pl.col("_dy"), pl.col("_x") + pl.col("_dx"))
        .join(cells, on=["_y", "_x"], suffix="_b")
        .filter(pl.col("station_key") < pl.col("station_key_b"))
        .select(a="station_key", b="station_key_b")
    )
    listed = transfers.select(
        a=pl.min_horizontal("source_station_key", "target_station_key"),
        b=pl.max_horizontal("source_station_key", "target_station_key"),
        listed_s="min_transfer_time_s",
    ).filter(pl.col("a") != pl.col("b"))
    listed = listed.group_by("a", "b").agg(pl.col("listed_s").min(), from_feed=pl.lit(True))

    end = points.rename({"station_key": "a", "station_lat": "_lat1", "station_lon": "_lon1"})
    other = points.rename({"station_key": "b", "station_lat": "_lat2", "station_lon": "_lon2"})
    return (
        near.join(listed, on=["a", "b"], how="full", coalesce=True)
        .join(end, on="a")
        .join(other, on="b")
        .with_columns(
            haversine_m(pl.col("_lat1"), pl.col("_lon1"), pl.col("_lat2"), pl.col("_lon2")).alias(
                "distance_m"
            ),
            pl.col("from_feed").fill_null(False),
        )
        .filter(pl.col("from_feed") | (pl.col("distance_m") <= max_m))
        .select(
            source_station_key="a",
            target_station_key="b",
            distance_m="distance_m",
            walk_s=pl.col("listed_s")
            .cast(pl.Float64)
            .fill_null(pl.col("distance_m") * WALK_DETOUR / WALK_SPEED_M_S),
            from_feed="from_feed",
        )
        .sort("source_station_key", "target_station_key")
    )


def walks_within(walks: pl.DataFrame, limit_m: int) -> list[Link]:
    wanted = pl.col("from_feed")
    if limit_m > 0:
        wanted = wanted | (pl.col("distance_m") <= limit_m)
    rows = walks.filter(wanted).select("source_station_key", "target_station_key")
    return rows.rows()


def _context_trips(edges: pl.DataFrame, weights: pl.DataFrame) -> pl.DataFrame:
    """Trips per day on each edge in every day type and band, `all` included."""
    days = pl.DataFrame(
        {
            "day": [name for name, dows in DAY_TYPES for _ in dows],
            "dow": [dow for _, dows in DAY_TYPES for dow in dows],
            "_days": [len(dows) for _, dows in DAY_TYPES for _ in dows],
        },
        schema_overrides={"dow": pl.Int8},
    )
    by_band = (
        weights.join(days, on="dow")
        .group_by("day", "band", "edge_key")
        .agg((pl.col("trips_per_day").sum() / pl.col("_days").first()).alias("trips"))
    )
    all_day = by_band.group_by("day", "edge_key").agg(pl.col("trips").sum(), band=pl.lit(ALL_DAY))
    return pl.concat([by_band, all_day.select(by_band.columns)]).join(
        edges.select("edge_key", "source_station_key", "target_station_key"), on="edge_key"
    )


def cut_impacts(
    edges: pl.DataFrame, weights: pl.DataFrame, walks: pl.DataFrame, inside: set[int]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """`(contexts, cuts)` for every day type, band and walking limit. See
    `CONTEXT_SCHEMA` and `CUT_SCHEMA`. Departures are trips per day in the
    context leaving the stations that are cut off, not counting the closed one."""
    trips = _context_trips(edges, weights)
    by_context = trips.partition_by("day", "band", as_dict=True)
    walking = {limit: walks_within(walks, limit) for limit in WALK_LIMITS_M}
    contexts: list[dict[str, object]] = []
    rows: list[dict[str, object]] = []

    for day, _ in DAY_TYPES:
        for band in (ALL_DAY, *(name for name, _start, _end in BANDS)):
            frame = by_context.get((day, band), trips.clear())
            directed = frame.group_by("source_station_key", "target_station_key").agg(
                pl.col("trips").sum()
            )
            running = directed.filter(pl.col("trips") >= MIN_TRIPS_PER_DAY)
            rides = running.select("source_station_key", "target_station_key").rows()
            departures: dict[int, float] = dict(
                running.group_by("source_station_key").agg(pl.col("trips").sum()).iter_rows()
            )
            total = sum(departures.values())
            for limit in WALK_LIMITS_M:
                found = find_cuts(rides, walking[limit], inside)
                behind = {v for c in found.station_cuts for v in c.cut}
                key = {"day": day, "band": band, "walk_m": limit}
                contexts.append(
                    key
                    | {
                        "stations": found.stations,
                        "links": found.links,
                        "station_cuts": len(found.station_cuts),
                        "link_cuts": len(found.link_cuts),
                        "departures": total,
                        "departures_behind": sum(departures.get(v, 0.0) for v in behind),
                    }
                )
                for kind, cuts in (("station", found.station_cuts), ("link", found.link_cuts)):
                    for c in cuts:
                        rows.append(
                            key
                            | {
                                "kind": kind,
                                "station_key": c.station,
                                "other_station_key": c.link,
                                "stations_cut": len(c.cut),
                                "departures_cut": sum(departures.get(v, 0.0) for v in c.cut),
                                "has_outside": any(v not in inside for v in c.cut),
                                "cut_station_keys": list(c.cut),
                            }
                        )

    return (
        pl.DataFrame(contexts, schema=CONTEXT_SCHEMA),
        pl.DataFrame(rows, schema=CUT_SCHEMA).sort(
            ["day", "band", "walk_m", "kind", "stations_cut", "departures_cut", "station_key"],
            descending=[False, False, False, True, True, True, False],
        ),
    )
