"""Checks that patterns lose nothing: every trip's ordered stops and times, rebuilt from
`pattern_stops` and `trip_times`, equal what `stop_times` says (Sprint 07, Objective 2).

    uv run python -m ingestion.transform.verify_patterns            # the latest Silver snapshot
    uv run python -m ingestion.transform.verify_patterns <version>

One `stop_times` bucket at a time, so the national feed fits the memory budget. Exits non-zero on
any difference.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .partitions import PARTITION_DIR, ordered_trips
from .silver_paths import SilverLayout

logger = logging.getLogger(__name__)
COLUMNS = ["trip_id", "position", "stop_id", "arrival_secs", "departure_secs"]


@dataclass(frozen=True)
class PatternCheck:
    trips: int
    events: int
    mismatched_trips: int
    mismatched_station_patterns: int = 0

    @property
    def passed(self) -> bool:
        return self.mismatched_trips == 0 and self.mismatched_station_patterns == 0


def _events(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.select(COLUMNS).sort("trip_id", "position")


def _expected(rows: pl.DataFrame) -> pl.DataFrame:
    ordered, _, _ = ordered_trips(rows)
    times = [
        (pl.col(c) if c in ordered.columns else pl.lit(None, dtype=pl.Int32).alias(c))
        for c in ("arrival_secs", "departure_secs")
    ]
    return _events(
        ordered.with_columns(
            pl.int_range(pl.len(), dtype=pl.Int32).over("trip_id").alias("position")
        ).select("trip_id", "position", "stop_id", *times)
    )


def _rebuilt(trip_times: pl.DataFrame, stops_of: pl.DataFrame) -> pl.DataFrame:
    joined = trip_times.join(stops_of, on="pattern_key", how="left")
    return _events(
        joined.with_columns(
            pl.int_ranges(pl.col("stop_id").list.len(), dtype=pl.Int32).alias("position")
        ).explode("stop_id", "arrival_secs", "departure_secs", "position", empty_as_null=False)
    )


def _station_mismatches(silver: Path) -> int:
    """Patterns whose station list is not their platforms' stations, position by position."""
    stops = pl.read_parquet(silver / "stops.parquet").select("stop_id", "station_id")
    expected = (
        pl.read_parquet(silver / "pattern_stops.parquet")
        .join(stops, on="stop_id", how="left")
        .select(
            "pattern_key",
            "position",
            pl.coalesce("station_id", "stop_id").alias("station_id"),
        )
    )
    got = pl.read_parquet(silver / "patterns.parquet").select("pattern_key", "station_pattern_key")
    got = got.join(
        pl.read_parquet(silver / "station_pattern_stops.parquet"),
        on="station_pattern_key",
        how="left",
    ).select("pattern_key", "position", "station_id")
    differing = pl.concat(
        [
            expected.join(got, on=["pattern_key", "position", "station_id"], how="anti"),
            got.join(expected, on=["pattern_key", "position", "station_id"], how="anti"),
        ]
    )
    return differing["pattern_key"].n_unique()


def verify(silver: Path) -> PatternCheck:
    """Compares every bucket under `silver` (a static Silver snapshot directory)."""
    pattern_stops = pl.read_parquet(silver / "pattern_stops.parquet")
    stops_of = (
        pattern_stops.sort("pattern_key", "position")
        .group_by("pattern_key", maintain_order=True)
        .agg(pl.col("stop_id"))
    )
    trips = events = bad = 0
    for stop_times in sorted((silver / PARTITION_DIR).glob("bucket=*.parquet")):
        trip_times = pl.read_parquet(silver / "trip_times" / stop_times.name)
        expected = _expected(pl.read_parquet(stop_times))
        rebuilt = _rebuilt(trip_times, stops_of)
        trips += trip_times.height
        events += expected.height
        if not expected.equals(rebuilt):
            differing = pl.concat(
                [
                    expected.join(rebuilt, on=COLUMNS, how="anti"),
                    rebuilt.join(expected, on=COLUMNS, how="anti"),
                ]
            )
            bad += differing["trip_id"].n_unique()
            logger.error("bucket %s: %d trips differ", stop_times.name, bad)
    return PatternCheck(trips, events, bad, _station_mismatches(silver))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("version", nargs="?", help="a Silver snapshot; default: latest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    layout = SilverLayout()
    version = args.version or layout.current_latest_version()
    if version is None:
        logger.error("no Silver snapshot yet")
        return 2
    result = verify(layout.final_dir(version))
    logger.info(
        "%s: %d trips, %d events rebuilt, %d trips differ, %d station patterns differ",
        version,
        result.trips,
        result.events,
        result.mismatched_trips,
        result.mismatched_station_patterns,
    )
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
