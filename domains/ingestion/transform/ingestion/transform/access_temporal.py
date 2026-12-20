"""Temporal connectivity of the Swiss network (Sprint 08, Objective 5).

Takes the reachability datasets of a grid of times and day types (`access_dataset`, one per cell)
and derives, per station and per canton:

* **time of day:** R(60) at each time; the evening loss R(21:00) / R(12:00); the early gap
  R(06:00) / R(12:00); the stations that reach almost nothing at 23:00;
* **day of week:** R(60) at 12:00 on Saturday and Sunday against the weekday;
* **last departures:** from the timetable, the latest departure from each station of the day's own
  trips; from the engine, the latest departure time, on a 15 minute grid, from which the station
  still reaches at least `USEFUL_MIN` places within 60 minutes.

Written to `data/silver/<source_id>/access/<snapshot>/temporal/`: `grid.parquet`,
`stations.parquet`, `cantons.parquet` and `summary.json`.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import tempfile
from pathlib import Path

import polars as pl

from .access_dataset import run_engine
from .silver_paths import access_root

logger = logging.getLogger(__name__)

DAYS: dict[str, dt.date] = {
    "weekday": dt.date(2027, 1, 19),
    "saturday": dt.date(2027, 1, 23),
    "sunday": dt.date(2027, 1, 24),
}
TIMES = ("06:00", "09:00", "12:00", "18:00", "21:00", "23:00")
NOON = "12:00"
#: Reaching fewer places than this within 60 minutes is "almost nothing".
FLOOR = 10
#: A departure is useful from a station if it reaches at least this many places within 60 minutes.
USEFUL_MIN = 10
#: Departures searched for the latest useful one: 19:00 to 26:00 (02:00 the next day), every 15 min.
USEFUL_FROM = 19 * 3600
USEFUL_TO = 26 * 3600
USEFUL_STEP = 900


def _label(time: str) -> str:
    return time.replace(":", "")


def grid_frame(version: str, days: dict[str, dt.date], times: tuple[str, ...]) -> pl.DataFrame:
    """R at every station for every day and time: one row per station, day and time."""
    root = access_root() / version / "reachability"
    frames = []
    for day, date in days.items():
        for time in times:
            path = root / date.isoformat() / _label(time) / "stations.parquet"
            if not path.exists():
                raise FileNotFoundError(
                    f"{path} is missing: run access_dataset {date} --time {time}"
                )
            frames.append(
                pl.read_parquet(path, columns=["station_idx", "r30", "r60", "r90"]).with_columns(
                    pl.lit(day).alias("day"), pl.lit(time).alias("time")
                )
            )
    return pl.concat(frames)


def last_departures(timetable: Path) -> pl.DataFrame:
    """The latest departure from each station of the date's own trips, in seconds after 00:00.
    The neighbouring dates' trips that the bundle carries across midnight do not count, and a
    trip's last stop is an arrival, not a departure."""
    trips = (
        pl.read_parquet(
            timetable / "trips.parquet", columns=["route_key", "day_shift", "departure_secs"]
        )
        .filter(pl.col("day_shift") == 0)
        .select("route_key", "departure_secs")
    )
    stops = pl.read_parquet(timetable / "routes.parquet").with_columns(
        (pl.col("position") == pl.col("position").max().over("route_key")).alias("terminal"),
        pl.col("position").cast(pl.Int64),
    )
    return (
        trips.with_columns(pl.int_ranges(pl.col("departure_secs").list.len()).alias("position"))
        .explode("departure_secs", "position", empty_as_null=True, keep_nulls=True)
        .join(stops, on=["route_key", "position"])
        .filter(~pl.col("terminal"))
        .group_by("station_idx")
        .agg(pl.col("departure_secs").max().alias("last_departure"))
        .cast({"last_departure": pl.Int64})
    )


def latest_useful(timetable: Path, scratch: Path) -> pl.DataFrame:
    """The latest departure (seconds after 00:00, on a 15 minute grid) from which each station still
    reaches at least `USEFUL_MIN` places within 60 minutes, one search per departure."""
    best: pl.DataFrame | None = None
    for depart in range(USEFUL_FROM, USEFUL_TO + 1, USEFUL_STEP):
        out = scratch / f"useful-{depart}"
        run_engine(timetable, out, depart, window=1, step=300)
        found = (
            pl.read_parquet(out / "samples.parquet", columns=["origin_idx", "r60"])
            .filter(pl.col("r60") >= USEFUL_MIN)
            .select(
                pl.col("origin_idx").alias("station_idx"), pl.lit(depart).alias("latest_useful")
            )
        )
        shutil.rmtree(out)
        # Later departures come last, so the latest one a station qualifies for wins.
        best = found if best is None else pl.concat([best, found]).group_by("station_idx").max()
    assert best is not None
    return best.cast({"station_idx": pl.UInt32, "latest_useful": pl.Int64})


def stations_table(
    version: str,
    days: dict[str, dt.date],
    times: tuple[str, ...],
    grid: pl.DataFrame,
    last: dict[str, pl.DataFrame],
    useful: dict[str, pl.DataFrame],
) -> pl.DataFrame:
    """One row per station in Switzerland, with R(60) at every time and day and what follows."""
    noon = _label(NOON)
    first = access_root() / version / "reachability" / days["weekday"].isoformat() / noon
    base = (
        pl.read_parquet(
            first / "stations.parquet",
            columns=["station_idx", "station_name", "lat", "lon", "canton", "in_switzerland"],
        )
        .filter(pl.col("in_switzerland"))
        .drop("in_switzerland")
    )
    wide = grid.select(
        "station_idx",
        pl.format("r60_{}_{}", "day", pl.col("time").str.replace(":", "")).alias("name"),
        "r60",
    ).pivot(on="name", index="station_idx", values="r60")
    table = base.join(wide, on="station_idx", how="left")

    def at(day: str, time: str) -> pl.Expr:
        return pl.col(f"r60_{day}_{_label(time)}")

    def ratio(top: pl.Expr, bottom: pl.Expr) -> pl.Expr:
        return pl.when(bottom >= FLOOR).then(top / bottom).otherwise(None)

    table = table.with_columns(
        ratio(at("weekday", "21:00"), at("weekday", NOON)).alias("evening_ratio"),
        ratio(at("weekday", "06:00"), at("weekday", NOON)).alias("early_ratio"),
        ratio(at("saturday", NOON), at("weekday", NOON)).alias("saturday_ratio"),
        ratio(at("sunday", NOON), at("weekday", NOON)).alias("sunday_ratio"),
        *[(at(day, "23:00") < FLOOR).alias(f"quiet_after_22_{day}") for day in days],
    )
    for day in days:
        table = table.join(
            last[day].rename({"last_departure": f"last_departure_{day}"}),
            on="station_idx",
            how="left",
        ).join(
            useful[day].rename({"latest_useful": f"latest_useful_{day}"}),
            on="station_idx",
            how="left",
        )
    return table.sort("station_idx")


def cantons_table(stations: pl.DataFrame, grid: pl.DataFrame) -> pl.DataFrame:
    """Per canton ('CH' is the whole country), day and time: stations, the median R(60) and the
    share of stations under the floor."""
    swiss = grid.join(stations.select("station_idx", "canton"), on="station_idx")
    parts = []
    for scope, frame in (
        ("CH", swiss),
        *[
            (c, swiss.filter(pl.col("canton") == c))
            for c in sorted(stations["canton"].drop_nulls().unique())
        ],
    ):
        parts.append(
            frame.group_by("day", "time")
            .agg(
                pl.len().alias("stations"),
                pl.col("r60").median().alias("median_r60"),
                (pl.col("r60") < FLOOR).mean().alias("share_under_floor"),
            )
            .with_columns(pl.lit(scope).alias("canton"))
        )
    return (
        pl.concat(parts)
        .select("canton", "day", "time", "stations", "median_r60", "share_under_floor")
        .sort("canton", "day", "time")
    )


def _clock(seconds: object) -> str | None:
    if not isinstance(seconds, int | float):
        return None
    total = int(seconds)
    return f"{total // 3600 % 24:02d}:{total % 3600 // 60:02d}" + (
        " (+1)" if total >= 86400 else ""
    )


def summary(
    stations: pl.DataFrame, cantons: pl.DataFrame, days: dict[str, dt.date]
) -> dict[str, object]:
    """The first findings, as numbers a note can quote."""
    served = stations.filter(pl.col(f"r60_weekday_{_label(NOON)}") >= FLOOR)
    by_canton = (
        served.group_by("canton")
        .agg(
            pl.len().alias("stations"),
            pl.col("evening_ratio").median().alias("evening_ratio"),
            pl.col("early_ratio").median().alias("early_ratio"),
            pl.col("saturday_ratio").median().alias("saturday_ratio"),
            pl.col("sunday_ratio").median().alias("sunday_ratio"),
            pl.col("last_departure_weekday").median().alias("last_departure_weekday"),
            pl.col("latest_useful_weekday").median().alias("latest_useful_weekday"),
            pl.col("quiet_after_22_weekday").mean().alias("share_quiet_after_22"),
        )
        .filter(pl.col("canton").is_not_null())
    )
    national = {
        "stations_in_switzerland": stations.height,
        "stations_with_service_at_noon": served.height,
        "floor": FLOOR,
        "median_ratio": {
            name: served[name].median()
            for name in ("evening_ratio", "early_ratio", "saturday_ratio", "sunday_ratio")
        },
        "quiet_after_22": {day: int(served[f"quiet_after_22_{day}"].sum()) for day in days},
        "median_r60": {
            f"{row['day']} {row['time']}": row["median_r60"]
            for row in cantons.filter(pl.col("canton") == "CH").iter_rows(named=True)
        },
        "median_last_departure": {
            day: _clock(served[f"last_departure_{day}"].median()) for day in days
        },
    }

    def pick(column: str, descending: bool, n: int = 5) -> list[dict[str, object]]:
        rows = (
            by_canton.filter(pl.col(column).is_not_null())
            .sort(column, descending=descending)
            .head(n)
        )
        return [
            {"canton": r["canton"], column: r[column], "stations": r["stations"]}
            for r in rows.iter_rows(named=True)
        ]

    return {
        "national": national,
        "evening_loss_largest": pick("evening_ratio", False),
        "evening_loss_smallest": pick("evening_ratio", True),
        "sunday_ratio_lowest": pick("sunday_ratio", False),
        "sunday_ratio_highest": pick("sunday_ratio", True),
        "earliest_last_departure": [
            {
                **r,
                "last_departure_weekday": _clock(r["last_departure_weekday"]),
                "latest_useful_weekday": _clock(r["latest_useful_weekday"]),
            }
            for r in by_canton.sort("last_departure_weekday").head(5).iter_rows(named=True)
        ],
    }


def build_temporal(
    version: str,
    days: dict[str, dt.date] | None = None,
    times: tuple[str, ...] = TIMES,
    out: Path | None = None,
) -> Path:
    days = days or DAYS
    root = access_root() / version
    out = out or root / "temporal"
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    grid = grid_frame(version, days, times)
    last: dict[str, pl.DataFrame] = {}
    useful: dict[str, pl.DataFrame] = {}
    with tempfile.TemporaryDirectory(dir=tmp) as scratch:
        for day, date in days.items():
            timetable = root / "timetable" / date.isoformat()
            last[day] = last_departures(timetable)
            useful[day] = latest_useful(timetable, Path(scratch))
            logger.info("%s: last and latest useful departures done", day)
    stations = stations_table(version, days, times, grid, last, useful)
    cantons = cantons_table(stations, grid)
    grid.write_parquet(tmp / "grid.parquet")
    stations.write_parquet(tmp / "stations.parquet")
    cantons.write_parquet(tmp / "cantons.parquet")
    found = summary(stations, cantons, days)
    (tmp / "days.json").write_text(
        json.dumps({day: date.isoformat() for day, date in days.items()}) + "\n"
    )
    (tmp / "summary.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Temporal connectivity from the reachability grid")
    parser.add_argument("--version", default=None, help="snapshot; default: the newest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    version = args.version or sorted(p.name for p in access_root().iterdir() if p.is_dir())[-1]
    print(build_temporal(version))


if __name__ == "__main__":
    main()
