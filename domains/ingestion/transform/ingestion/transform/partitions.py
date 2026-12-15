"""`stop_times` stored in trip buckets (contract 4).

The national `stop_times` is about 50M rows, so it is never held whole: it is written as
`N_BUCKETS` Parquet files, `stop_times/bucket=NN.parquet`, and every stage reads one file at a
time. A trip's rows all land in one bucket, so anything that pairs a trip's consecutive stops is
exact within a bucket.

The bucket of a trip is decided once, when the files are written (Polars' `hash`, which is not
stable across Polars versions, so the contract records which Polars wrote them). Readers read the
files; they never recompute a trip's bucket.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl

from .contract import typed

N_BUCKETS = 32
PARTITION_DIR = "stop_times"


def bucket_path(root: Path, bucket: int) -> Path:
    return root / PARTITION_DIR / f"bucket={bucket:02d}.parquet"


def typed_buckets(raw_stop_times: pl.LazyFrame) -> Iterator[tuple[int, pl.DataFrame]]:
    """Each bucket of the raw `stop_times`, typed, one at a time. Filtering comes before typing:
    parsing times for all ~50M rows up front costs more than 3 GB. Buckets that hold no
    trips are skipped."""
    for bucket in range(N_BUCKETS):
        rows = (
            raw_stop_times.filter(pl.col("trip_id").hash() % N_BUCKETS == bucket)
            .collect(engine="streaming")
            .lazy()
        )
        frame = typed("stop_times", rows).collect()
        if frame.height:
            yield bucket, frame


def read_buckets(root: Path) -> Iterator[pl.DataFrame]:
    """The partitions written under `root`, in bucket order."""
    for path in sorted((root / PARTITION_DIR).glob("bucket=*.parquet")):
        yield pl.read_parquet(path)
