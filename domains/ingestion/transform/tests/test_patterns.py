from __future__ import annotations

import json

import polars as pl
import pytest

from ingestion.transform.ids import KeyCollisionError
from ingestion.transform.partitions import typed_buckets
from ingestion.transform.patterns import PatternBuilder, station_layer
from ingestion.transform.pipeline import transform_snapshot
from ingestion.transform.snapshots import Snapshot
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC
from ingestion.transform.verify_patterns import verify

from .conftest import write_snapshot


def _rows(events: list[tuple[str, str, int, str | None, str | None]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "trip_id": [e[0] for e in events],
            "stop_id": [e[1] for e in events],
            "stop_sequence": [e[2] for e in events],
            "arrival_time": [e[3] for e in events],
            "departure_time": [e[4] for e in events],
        }
    )


def _typed(raw: pl.DataFrame) -> pl.DataFrame:
    return pl.concat([frame for _, frame in typed_buckets(raw.lazy())])


# Two trips on one pattern, one on another, one broken (a sequence number naming two stops),
# one with a repeated row and numbering that skips.
EVENTS = [
    ("T1", "A", 1, "08:00:00", "08:01:00"),
    ("T1", "B", 2, "08:10:00", "08:11:00"),
    ("T1", "C", 3, "08:20:00", "08:20:00"),
    ("T2", "A", 1, "09:00:00", "09:01:00"),
    ("T2", "B", 2, "09:10:00", "09:11:00"),
    ("T2", "C", 3, "09:20:00", None),
    ("T3", "C", 1, "10:00:00", "10:00:00"),
    ("T3", "A", 2, None, None),
    ("BAD", "A", 1, "11:00:00", "11:00:00"),
    ("BAD", "B", 1, "11:05:00", "11:05:00"),
    ("T4", "A", 10, "12:00:00", "12:00:00"),
    ("T4", "A", 10, "12:00:30", "12:00:30"),
    ("T4", "B", 20, "12:10:00", "12:10:00"),
]


def test_trips_on_the_same_stops_share_a_pattern_and_keep_their_own_times():
    builder = PatternBuilder(SRC)
    trip_times = builder.add_bucket(_typed(_rows(EVENTS)))
    patterns, stops = builder.tables()

    by_trip = {r["trip_id"]: r for r in trip_times.iter_rows(named=True)}
    assert set(by_trip) == {"T1", "T2", "T3", "T4"}
    assert by_trip["T1"]["pattern_key"] == by_trip["T2"]["pattern_key"]
    assert by_trip["T1"]["pattern_key"] != by_trip["T3"]["pattern_key"]
    assert by_trip["T1"]["departure_secs"] == [8 * 3600 + 60, 8 * 3600 + 660, 8 * 3600 + 1200]
    assert by_trip["T2"]["departure_secs"] == [9 * 3600 + 60, 9 * 3600 + 660, None]
    assert by_trip["T3"]["arrival_secs"] == [10 * 3600, None]
    # A repeated sequence number keeps its first row; a sequence that skips is still in order.
    assert by_trip["T4"]["arrival_secs"] == [12 * 3600, 12 * 3600 + 600]

    assert patterns.height == 3
    shared = patterns.filter(pl.col("pattern_key") == by_trip["T1"]["pattern_key"]).row(
        0, named=True
    )
    assert (shared["n_stops"], shared["n_trips"]) == (3, 2)
    abc = stops.filter(pl.col("pattern_key") == by_trip["T1"]["pattern_key"]).sort("position")
    assert abc["stop_id"].to_list() == ["A", "B", "C"]
    assert abc["position"].to_list() == [0, 1, 2]


def test_a_broken_trip_gets_no_pattern_and_is_counted():
    builder = PatternBuilder(SRC)
    trip_times = builder.add_bucket(_typed(_rows(EVENTS)))
    assert "BAD" not in trip_times["trip_id"].to_list()
    assert builder.trips_without_pattern == 1
    assert builder.trips == 4


def test_a_pattern_seen_in_two_buckets_is_one_pattern_with_both_counts():
    builder = PatternBuilder(SRC)
    first = _typed(_rows(EVENTS[:3]))
    second = _typed(_rows(EVENTS[3:6]))
    a, b = builder.add_bucket(first), builder.add_bucket(second)
    assert a["pattern_key"][0] == b["pattern_key"][0]
    patterns, stops = builder.tables()
    assert patterns.height == 1 and patterns["n_trips"][0] == 2
    assert stops.height == 3


def test_keys_depend_on_the_source():
    one, other = PatternBuilder("a"), PatternBuilder("b")
    rows = _typed(_rows(EVENTS[:3]))
    assert one.add_bucket(rows)["pattern_key"][0] != other.add_bucket(rows)["pattern_key"][0]


def test_two_stop_lists_with_one_key_are_refused(monkeypatch):
    monkeypatch.setattr("ingestion.transform.patterns.stable_key", lambda *a: 7)
    builder = PatternBuilder(SRC)
    with pytest.raises(KeyCollisionError):
        builder.add_bucket(_typed(_rows(EVENTS[:3] + EVENTS[6:8])))


def test_silver_patterns_rebuild_every_trip_exactly(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    path = write_snapshot(bronze_root, "gtfs_fp2026_20260805", small_tables)

    result = transform_snapshot(Snapshot("gtfs_fp2026_20260805", path))

    assert result.silver_path is not None and result.artifact_row_counts is not None
    counts = result.artifact_row_counts
    assert counts["patterns"] > 0 and counts["pattern_stops"] >= counts["patterns"]
    assert counts["trip_times"] > 0
    meta = json.loads((result.silver_path / "contract.json").read_text())
    assert meta["patterns"]["trips_without_pattern"] == 0

    check = verify(result.silver_path)
    assert check.passed and check.trips == counts["trip_times"] and check.events > 0


def test_verification_notices_a_changed_time(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    timed = small_tables["stop_times"].with_columns(
        arrival_time=pl.lit("08:00:00"), departure_time=pl.lit("08:01:00")
    )
    path = write_snapshot(
        bronze_root, "gtfs_fp2026_20260805", {**small_tables, "stop_times": timed}
    )
    result = transform_snapshot(Snapshot("gtfs_fp2026_20260805", path))
    assert result.silver_path is not None
    assert verify(result.silver_path).passed

    target = sorted((result.silver_path / "trip_times").glob("bucket=*.parquet"))[0]
    frame = pl.read_parquet(target)
    frame.with_columns(
        pl.col("arrival_secs").list.eval(pl.element() + 1).alias("arrival_secs")
    ).write_parquet(target)

    assert not verify(result.silver_path).passed


def test_platforms_of_one_station_make_one_station_pattern():
    # Platforms A1 and A2 are one station; so are C1 and C2. The two trips differ only in platform.
    events: list[tuple[str, str, int, str | None, str | None]] = [
        ("T1", "A1", 1, None, None),
        ("T1", "B", 2, None, None),
        ("T1", "C1", 3, None, None),
        ("T2", "A2", 1, None, None),
        ("T2", "B", 2, None, None),
        ("T2", "C2", 3, None, None),
        ("T3", "A1", 1, None, None),
        ("T3", "D", 2, None, None),
    ]
    builder = PatternBuilder(SRC)
    trip_times = builder.add_bucket(_typed(_rows(events)))
    patterns, pattern_stops = builder.tables()
    stops = pl.DataFrame(
        {
            "stop_id": ["A1", "A2", "B", "C1", "C2"],  # D is not in the feed's stops
            "station_id": ["A", "A", "B", "C", "C"],
        }
    )

    out, station_patterns, station_stops = station_layer(patterns, pattern_stops, stops, SRC)

    assert patterns.height == 3 and station_patterns.height == 2
    key_of = {
        r["trip_id"]: out.filter(pl.col("pattern_key") == r["pattern_key"])["station_pattern_key"][
            0
        ]
        for r in trip_times.iter_rows(named=True)
    }
    assert key_of["T1"] == key_of["T2"] != key_of["T3"]
    shared = station_patterns.filter(pl.col("station_pattern_key") == key_of["T1"]).row(
        0, named=True
    )
    assert (shared["n_stops"], shared["n_patterns"], shared["n_trips"]) == (3, 2, 2)
    listed = station_stops.filter(pl.col("station_pattern_key") == key_of["T1"]).sort("position")
    assert listed["station_id"].to_list() == ["A", "B", "C"]
    # A stop the feed does not describe is its own station.
    lone = station_stops.filter(pl.col("station_pattern_key") == key_of["T3"]).sort("position")
    assert lone["station_id"].to_list() == ["A", "D"]


def test_the_station_layer_is_checked_with_the_rest(
    bronze_root, silver_root, graph_root, small_tables, monkeypatch
):
    monkeypatch.setenv("GTFS_S_SILVER_DIR", str(silver_root))
    monkeypatch.setenv("GTFS_S_SILVER_GRAPH_DIR", str(graph_root))
    path = write_snapshot(bronze_root, "gtfs_fp2026_20260805", small_tables)
    result = transform_snapshot(Snapshot("gtfs_fp2026_20260805", path))
    assert result.silver_path is not None and result.artifact_row_counts is not None
    assert result.artifact_row_counts["station_patterns"] <= result.artifact_row_counts["patterns"]
    assert verify(result.silver_path).mismatched_station_patterns == 0

    target = result.silver_path / "station_pattern_stops.parquet"
    frame = pl.read_parquet(target)
    frame.with_columns(pl.lit("WRONG").alias("station_id")).write_parquet(target)

    assert verify(result.silver_path).mismatched_station_patterns > 0
