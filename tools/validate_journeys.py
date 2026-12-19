"""Validation of the routing engine on real journeys (Sprint 08, Objective 2).

For some well-known station pairs, at a given time, compares the engine's earliest arrival with an
independent search written in Polars over the same date's trips: a direct trip, or two trips with
one change of 120 s at a station, and no walking. The engine may find something *earlier* (a
walk, or more changes), never later; every such case is printed with its legs.

Run from the repository root, after `access_bundle` and `cargo build --release -p access`:
`uv run --project domains/ingestion/transform python tools/validate_journeys.py [YYYY-MM-DD] [HH:MM]`.
"""

import json
import subprocess
import sys
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = "gtfs_fp2027_20261215"
ENGINE = ROOT / "domains/ingestion/extract/target/release/access"
CHANGE = 120

ORIGIN = ("8503000", "Zürich HB")
TARGETS = [
    ("8507000", "Bern"),
    ("8500010", "Basel SBB"),
    ("8509000", "Chur"),
    ("8505300", "Lugano"),
    ("8507492", "Interlaken Ost"),
]


def clock(secs: int) -> str:
    return f"{secs // 3600:02d}:{secs % 3600 // 60:02d}"


def calls(folder: Path) -> pl.DataFrame:
    """One row per call of every trip: trip, position, station, arrival, departure."""
    trips = pl.read_parquet(folder / "trips.parquet").with_row_index("trip")
    routes = (
        pl.read_parquet(folder / "routes.parquet")
        .group_by("route_key")
        .agg(pl.col("station_idx").sort_by("position").alias("stations"))
    )
    return (
        trips.join(routes, on="route_key")
        .select("trip", "stations", "arrival_secs", "departure_secs")
        .explode("stations", "arrival_secs", "departure_secs", empty_as_null=True, keep_nulls=True)
        .rename({"stations": "station", "arrival_secs": "arr", "departure_secs": "dep"})
        .with_columns(pl.col("trip").cum_count().over("trip").alias("pos"))
    )


def independent(table: pl.DataFrame, origin: int, target: int, depart: int) -> int | None:
    """Earliest arrival at `target` with at most one change and no walking."""
    first = table.filter((pl.col("station") == origin) & (pl.col("dep") >= depart)).select(
        "trip", pl.col("pos").alias("p0")
    )
    reached = (
        first.join(table, on="trip")
        .filter(pl.col("pos") > pl.col("p0"))
        .select(pl.col("station").alias("x"), pl.col("arr").alias("ax"))
    )
    direct = reached.filter(pl.col("x") == target)["ax"].min()
    best_by_station = reached.group_by("x").agg(pl.col("ax").min())
    second = (
        best_by_station.join(table, left_on="x", right_on="station")
        .filter(pl.col("dep") >= pl.col("ax") + CHANGE)
        .select("trip", pl.col("pos").alias("p1"))
    )
    via = (
        second.join(table.filter(pl.col("station") == target), on="trip")
        .filter(pl.col("pos") > pl.col("p1"))["arr"]
        .min()
    )
    options = [v for v in (direct, via) if v is not None]
    return min(options) if options else None


def engine(folder: Path, origin: int, target: int, depart: int) -> tuple[dict, list[dict]]:
    out = subprocess.run(
        [
            str(ENGINE),
            "journey",
            str(folder),
            "--from",
            str(origin),
            "--to",
            str(target),
            "--depart",
            str(depart),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return json.loads(out[0]), [json.loads(line) for line in out[1:]]


def main() -> None:
    date = sys.argv[1] if len(sys.argv) > 1 else "2027-01-19"
    hh, mm = (sys.argv[2] if len(sys.argv) > 2 else "12:00").split(":")
    depart = int(hh) * 3600 + int(mm) * 60
    folder = ROOT / "data/silver/ch-opentransportdata/access" / SNAPSHOT / "timetable" / date
    stations = pl.read_parquet(folder / "stations.parquet")
    idx = dict(zip(stations["station_id"], stations["station_idx"], strict=True))
    name = {v: k for k, v in idx.items()}
    table = calls(folder)

    print(f"{date}, leaving {ORIGIN[1]} at {clock(depart)}")
    print(
        f"{'to':16} {'engine':>7} {'took':>6} {'vehicles':>8} {'independent (<=1 change)':>26}  verdict"
    )
    failed = False
    for station_id, label in TARGETS:
        info, legs = engine(folder, idx[ORIGIN[0]], idx[station_id], depart)
        want = independent(table, idx[ORIGIN[0]], idx[station_id], depart)
        if not info["reached"]:
            print(f"{label:16} not reached")
            failed = True
            continue
        got = info["arrival"]
        if want is None:
            verdict = "engine only (needs more than one change)"
        elif got == want:
            verdict = "same"
        elif got < want:
            verdict = "engine earlier, see legs"
        else:
            verdict = "ENGINE LATER: wrong"
            failed = True
        print(
            f"{label:16} {clock(got):>7} {(got - depart) // 60:>4} m {info['vehicles']:>8} "
            f"{clock(want) if want is not None else '-':>26}  {verdict}"
        )
        if verdict != "same":
            for leg in legs:
                print(
                    f"    {leg['kind']:4} {leg['mode'] or '':8} {name[leg['from']]} -> {name[leg['to']]} "
                    f"{clock(leg['depart'])}-{clock(leg['arrive'])}"
                )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
