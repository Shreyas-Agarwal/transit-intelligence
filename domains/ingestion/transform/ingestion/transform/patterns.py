"""Journey patterns (contract 4, Sprint 07 Objective 2).

A **pattern** is the ordered list of platforms (`stop_id`) a trip calls at. Most trips share one:
the national feed has about 3 M trips and about 100,000 patterns. Silver keeps three tables
beside `stop_times`:

* `patterns`: `(pattern_key, n_stops, n_trips)`, one row per pattern.
* `pattern_stops`: `(pattern_key, position, stop_id)`, `position` counted from 0.
* `station_patterns` and `station_pattern_stops`: the same patterns one level up. Each pattern
  points at a `station_pattern_key`, the list of stations at the same positions. Platforms stay
  the canonical grain (a delay cascade needs the platform a train holds, and the real-time feed
  names platforms); the station level is for questions about the network, where platform 3 or 5
  makes no difference.
* `trip_times/bucket=NN.parquet`: one row per trip, `(trip_id, pattern_key, arrival_secs,
  departure_secs)`, the two time columns being lists aligned to the pattern's positions. Buckets
  are those of `stop_times`, so a trip's times and its events are in the same bucket number.

`stop_times` stays the event table: the real-time join on `(trip_id, stop_sequence)` and the rule
that no adjacency is invented (ADR 0016) are unchanged. Patterns make a city's trips a small
lookup, and give a simulation a path through platforms.

Only trips `partitions.ordered_trips` accepts get a pattern; a trip with a hole in its stop order
gets none and is counted, as it gets no edges.

A station pattern has as many positions as its platform pattern, so `trip_times` fits both, and a
move between two platforms of one station shows as that station twice in a row. A stop the feed does
not describe is its own station, as in `stations.assign_stations`.

`pattern_key` is `stable_key(source_id, "pattern", stop_ids joined by NUL)`. It is the same for
the same stop list within one snapshot. It is **not** an identity across snapshots: platform ids
are reassigned between feeds.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import polars as pl

from .ids import KeyCollisionError, stable_key
from .partitions import ordered_trips

SEPARATOR = "\x00"
TIME_COLUMNS = ("arrival_secs", "departure_secs")


def pattern_key(source_id: str, stop_ids: list[str]) -> int:
    return stable_key(source_id, "pattern", SEPARATOR.join(stop_ids))


@dataclass
class PatternBuilder:
    """Turns `stop_times` buckets into `trip_times` and collects the patterns they use."""

    source_id: str
    trips: int = 0
    trips_without_pattern: int = 0
    # pattern_key -> full digest of its stop list, to catch two lists sharing a 53-bit key.
    _digests: dict[int, bytes] = field(default_factory=dict)
    _trip_counts: dict[int, int] = field(default_factory=dict)
    _new: list[pl.DataFrame] = field(default_factory=list)

    def add_bucket(self, rows: pl.DataFrame) -> pl.DataFrame:
        """`trip_times` of one typed `stop_times` bucket."""
        ordered, broken, _ = ordered_trips(rows)
        self.trips_without_pattern += broken
        # A feed without times still gets lists, of nulls, aligned to the pattern.
        absent = [c for c in TIME_COLUMNS if c not in ordered.columns]
        trips = (
            ordered.lazy()
            .with_columns(pl.lit(None, dtype=pl.Int32).alias(c) for c in absent)
            .group_by("trip_id", maintain_order=True)
            .agg(pl.col("stop_id"), *[pl.col(c).cast(pl.Int32) for c in TIME_COLUMNS])
            .with_columns(pl.col("stop_id").list.join(SEPARATOR).alias("_stops"))
            .collect()
        )
        # A null stop id makes the joined list null: no usable pattern.
        unusable = trips["_stops"].is_null()
        self.trips_without_pattern += int(unusable.sum())
        trips = trips.filter(~unusable)
        self.trips += trips.height

        fresh: list[tuple[str, int]] = []
        keyed = pl.DataFrame(
            [(joined, self._key(joined, fresh)) for joined in trips["_stops"].unique().to_list()],
            schema={"_stops": pl.String, "pattern_key": pl.Int64},
            orient="row",
        )
        trips = trips.join(keyed, on="_stops", how="left")
        for key, count in trips.group_by("pattern_key").len().iter_rows():
            self._trip_counts[key] = self._trip_counts.get(key, 0) + count
        if fresh:
            self._new.append(
                pl.DataFrame(
                    fresh, schema={"_stops": pl.String, "pattern_key": pl.Int64}, orient="row"
                )
            )
        return trips.select("trip_id", "pattern_key", "arrival_secs", "departure_secs")

    def _key(self, joined: str, fresh: list[tuple[str, int]]) -> int:
        key = stable_key(self.source_id, "pattern", joined)
        digest = hashlib.blake2b(joined.encode(), digest_size=16).digest()
        is_new = key not in self._digests
        if self._digests.setdefault(key, digest) != digest:
            raise KeyCollisionError(f"pattern: two different stop lists both hash to {key}")
        if is_new:
            fresh.append((joined, key))
        return key

    def tables(self) -> tuple[pl.DataFrame, pl.DataFrame]:
        """`(patterns, pattern_stops)` for every pattern seen."""
        if not self._new:
            empty = pl.DataFrame(
                schema={"pattern_key": pl.Int64, "position": pl.Int32, "stop_id": pl.String}
            )
            return (
                pl.DataFrame(
                    schema={"pattern_key": pl.Int64, "n_stops": pl.Int32, "n_trips": pl.UInt32}
                ),
                empty,
            )
        found = (
            pl.concat(self._new)
            .unique("pattern_key")
            .with_columns(pl.col("_stops").str.split(SEPARATOR).alias("stop_id"))
            .sort("pattern_key")
        )
        patterns = found.select(
            "pattern_key",
            pl.col("stop_id").list.len().cast(pl.Int32).alias("n_stops"),
            pl.col("pattern_key")
            .replace_strict(self._trip_counts, return_dtype=pl.UInt32)
            .alias("n_trips"),
        )
        stops = (
            found.select(
                "pattern_key",
                pl.int_ranges(pl.col("stop_id").list.len(), dtype=pl.Int32).alias("position"),
                "stop_id",
            )
            .explode("position", "stop_id", empty_as_null=False)
            .select("pattern_key", "position", "stop_id")
        )
        return patterns, stops


def station_layer(
    patterns: pl.DataFrame, pattern_stops: pl.DataFrame, stops: pl.DataFrame, source_id: str
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """`(patterns, station_patterns, station_pattern_stops)`: `patterns` gains
    `station_pattern_key`, and the station-level tables are derived from the platform ones.

    `station_pattern_key = stable_key(source_id, "station_pattern", station ids joined by NUL)`."""
    station_of = stops.select("stop_id", "station_id")
    stationed = (
        pattern_stops.join(station_of, on="stop_id", how="left")
        .with_columns(pl.coalesce("station_id", "stop_id").alias("station_id"))
        .sort("pattern_key", "position")
    )
    lists = (
        stationed.group_by("pattern_key", maintain_order=True)
        .agg(pl.col("station_id"))
        .with_columns(pl.col("station_id").list.join(SEPARATOR).alias("_stations"))
    )
    digests: dict[int, bytes] = {}
    keyed: list[tuple[str, int]] = []
    for joined in lists["_stations"].unique().to_list():
        key = stable_key(source_id, "station_pattern", joined)
        digest = hashlib.blake2b(joined.encode(), digest_size=16).digest()
        if digests.setdefault(key, digest) != digest:
            raise KeyCollisionError(f"station pattern: two different lists both hash to {key}")
        keyed.append((joined, key))
    keys = pl.DataFrame(
        keyed, schema={"_stations": pl.String, "station_pattern_key": pl.Int64}, orient="row"
    )
    lists = lists.join(keys, on="_stations", how="left")

    out = patterns.join(
        lists.select("pattern_key", "station_pattern_key"), on="pattern_key", how="left"
    )
    unique = lists.unique("station_pattern_key").sort("station_pattern_key")
    counts = out.group_by("station_pattern_key").agg(
        pl.len().cast(pl.UInt32).alias("n_patterns"), pl.col("n_trips").sum().alias("n_trips")
    )
    station_patterns = (
        unique.select(
            "station_pattern_key",
            pl.col("station_id").list.len().cast(pl.Int32).alias("n_stops"),
        )
        .join(counts, on="station_pattern_key", how="left")
        .sort("station_pattern_key")
    )
    station_stops = (
        unique.select(
            "station_pattern_key",
            pl.int_ranges(pl.col("station_id").list.len(), dtype=pl.Int32).alias("position"),
            "station_id",
        )
        .explode("position", "station_id", empty_as_null=False)
        .select("station_pattern_key", "position", "station_id")
    )
    return out, station_patterns, station_stops
