"""Service frequency, mode dependency and underserved places (Sprint 08, Objective 6).

Mostly the timetable, with no routing: from the access bundles of a weekday, a Saturday and a
Sunday it counts the departures of each station by hour and by mode. Joined to the reachability
dataset of the weekday at 12:00 and to the engine's trips to ten hub places, per station and per
municipality, it gives

* **frequency:** departures per hour by hour of day; the daytime rate (06:00-22:00); the hours of
  service; the lowest-frequency municipalities that still have any service;
* **mode dependency:** the share of departures by mode; municipalities served by bus alone; those
  with rail on some days of the week but not on all;
* **the poorest connectivity:** the bottom decile of R(60), and what its members share;
* **a composite index** whose five components are published as columns before any score, with
  equal weights that are stated and not tuned.

Written to `data/silver/<source_id>/access/<snapshot>/frequency/`: `hourly.parquet`,
`stations.parquet`, `municipalities.parquet`, `cantons.parquet`, `hubs.json` and `summary.json`.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import shutil
import subprocess
from pathlib import Path

import polars as pl

from .access_dataset import engine_binary
from .access_geo import country, locate_municipality, municipalities
from .access_temporal import DAYS
from .silver_paths import access_root

logger = logging.getLogger(__name__)

NOON = "12:00"
#: The daytime rate counts the hours from 06:00 up to 22:00.
DAY_FROM, DAY_TO = 6, 22
CITY = r"^(St\. \S+|[^, ]+)"  # the city in a place name: "Zürich HB", "Basel, Bahnhof"
HUBS = 10
#: Hub trips are searched at the baseline window, up to four hours.
HUB_HORIZON_S = 14_400
#: Equal weights over five components; the reach component is the mean of three percentile ranks.
COMPONENTS = ("reach", "frequency", "modes", "service_hours", "hub_changes")
WEIGHT = 1 / len(COMPONENTS)


def departures_table(timetable: Path) -> pl.DataFrame:
    """The departures of the date's own trips, by station, service-day hour and mode index. A trip's
    last stop is an arrival, not a departure, and neighbouring dates' trips do not count."""
    trips = (
        pl.read_parquet(
            timetable / "trips.parquet",
            columns=["route_key", "mode", "day_shift", "departure_secs"],
        )
        .filter(pl.col("day_shift") == 0)
        .select("route_key", "mode", "departure_secs")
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
        .group_by("station_idx", (pl.col("departure_secs") // 3600).alias("hour"), "mode")
        .agg(pl.len().alias("departures"))
        .cast({"hour": pl.Int32, "mode": pl.Int32, "departures": pl.Int64})
    )


def hourly_frame(version: str, days: dict[str, dt.date]) -> tuple[pl.DataFrame, list[str]]:
    """Departures per station, day, hour and mode name, and the mode names."""
    frames = []
    modes: list[str] = []
    for day, date in days.items():
        folder = access_root() / version / "timetable" / date.isoformat()
        names = json.loads((folder / "meta.json").read_text())["modes"]
        modes = sorted({*modes, *names})
        table = departures_table(folder).with_columns(
            pl.col("mode").replace_strict(dict(enumerate(names)), return_dtype=pl.String),
            pl.lit(day).alias("day"),
        )
        frames.append(table)
    return pl.concat(frames), modes


def station_metrics(hourly: pl.DataFrame, modes: list[str], days: list[str]) -> pl.DataFrame:
    """One row per station that has a departure: the totals, the daytime rate, the hours of service
    and the departures by mode, for each day type."""
    parts = []
    for day in days:
        d = hourly.filter(pl.col("day") == day)
        by_hour = d.group_by("station_idx", "hour").agg(pl.col("departures").sum())
        base = by_hour.group_by("station_idx").agg(
            pl.col("departures").sum().alias(f"dep_{day}"),
            pl.col("departures")
            .filter(pl.col("hour").is_between(DAY_FROM, DAY_TO - 1))
            .sum()
            .truediv(DAY_TO - DAY_FROM)
            .alias(f"dph_{day}"),
            pl.col("departures").max().alias(f"peak_{day}"),
            pl.len().alias(f"hours_{day}"),
        )
        by_mode = d.pivot(
            on="mode", index="station_idx", values="departures", aggregate_function="sum"
        )
        by_mode = by_mode.rename(
            {m: f"dep_{m}_{day}" for m in by_mode.columns if m != "station_idx"}
        )
        for mode in modes:
            if f"dep_{mode}_{day}" not in by_mode.columns:
                by_mode = by_mode.with_columns(
                    pl.lit(None, dtype=pl.UInt32).alias(f"dep_{mode}_{day}")
                )
        parts.append(base.join(by_mode, on="station_idx", how="left"))
    out = parts[0]
    for part in parts[1:]:
        out = out.join(part, on="station_idx", how="full", coalesce=True)
    number = pl.selectors.numeric() - pl.selectors.by_name("station_idx")
    out = out.with_columns(number.fill_null(0))
    rail = [pl.col(f"dep_rail_{day}") > 0 for day in days]
    return out.with_columns(pl.sum_horizontal(rail).alias("rail_days")).sort("station_idx")


def choose_hubs(
    stations: pl.DataFrame, base: pl.DataFrame, places: pl.DataFrame, n: int = HUBS
) -> pl.DataFrame:
    """The `n` cities in Switzerland with the most departures on a weekday: the largest places by
    service, since the timetable knows nothing of population. `base` maps stations to places and
    `places` names them. Stops are named "City, Stop" or "City Station", so each city is counted
    once, by its busiest place."""
    ranked = (
        stations.select("station_idx", "dep_weekday")
        .join(base.filter(pl.col("dest")).select("station_idx", "place_idx"), on="station_idx")
        .group_by("place_idx")
        .agg(pl.col("dep_weekday").sum().alias("departures"))
        .join(places.select("place_idx", "place_name"), on="place_idx")
        .with_columns(pl.col("place_name").str.extract(CITY, 1).alias("city"))
        .sort("departures", "place_idx", descending=[True, False])
    )
    return ranked.group_by("city", maintain_order=True).first().head(n).drop("city")


def run_hubs(timetable: Path, hubs: list[int], out: Path, depart: int) -> pl.DataFrame:
    """Every station's typical trip to each hub, from the engine."""
    subprocess.run(
        [
            str(engine_binary()), "hubs", str(timetable), "--out", str(out),
            "--hubs", ",".join(str(h) for h in hubs), "--depart", str(depart),
            "--horizon", str(HUB_HORIZON_S),
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    return pl.read_parquet(out / "hubs.parquet")


def border_km(lat: pl.Series, lon: pl.Series) -> pl.Series:
    """The distance of each position to the country's outline, in kilometres: to the nearest point
    of a segment of the outline, which is simplified to about 500 m."""
    rings = [ring for polygon in country().polygons for ring in polygon]
    segments = pl.DataFrame(
        [
            (x1, y1, x2, y2)
            for ring in rings
            for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False)
        ],
        schema={"x1": pl.Float64, "y1": pl.Float64, "x2": pl.Float64, "y2": pl.Float64},
        orient="row",
    )
    out = []
    for la, lo in zip(lat.to_list(), lon.to_list(), strict=True):
        # Kilometres around the point, so the nearest point of a segment is a plain projection.
        kx = 111.32 * math.cos(math.radians(la))
        ax, ay = (segments["x1"] - lo) * kx, (segments["y1"] - la) * 111.32
        bx, by = (segments["x2"] - lo) * kx, (segments["y2"] - la) * 111.32
        dx, dy = bx - ax, by - ay
        length = (dx * dx + dy * dy).replace(0.0, 1.0)
        t = ((-ax * dx - ay * dy) / length).clip(0.0, 1.0)
        px, py = ax + t * dx, ay + t * dy
        distance = ((px * px + py * py) ** 0.5).min()
        out.append(float(distance) if isinstance(distance, int | float) else 0.0)
    return pl.Series("border_km", out)


def municipality_table(
    stations: pl.DataFrame, modes: list[str], days: list[str], names: pl.DataFrame
) -> pl.DataFrame:
    """One row per municipality with a station: frequency, modes, the best-served station's reach
    and trips to the hubs, the component columns and the score."""
    dep = [f"dep_{m}_weekday" for m in modes]
    rows = (
        stations.sort("r60", "station_idx", descending=[True, False])
        .group_by("bfs", maintain_order=True)
        .agg(
            pl.len().alias("stations"),
            pl.col("dep_weekday").sum().alias("dep_weekday"),
            pl.col("dep_saturday").sum().alias("dep_saturday"),
            pl.col("dep_sunday").sum().alias("dep_sunday"),
            pl.col("dph_weekday").max().alias("dph_weekday"),
            pl.col("dph_saturday").max().alias("dph_saturday"),
            pl.col("dph_sunday").max().alias("dph_sunday"),
            *[pl.col(c).sum() for c in dep],
            *[pl.col(f"dep_rail_{d}").sum().alias(f"rail_{d}") for d in days],
            pl.col("station_idx").first().alias("best_station"),
            pl.col("r30").first().alias("r30"),
            pl.col("r60").first().alias("r60"),
            pl.col("r90").first().alias("r90"),
            pl.col("r60").median().alias("r60_median"),
            pl.col("hours_weekday").first().alias("hours_weekday"),
            pl.col("hubs_reached").first().alias("hubs_reached"),
            pl.col("hub_changes").first().alias("hub_changes"),
            pl.col("hub_minutes").first().alias("hub_minutes"),
            pl.col("border_km").first().alias("border_km"),
        )
        .join(names, on="bfs")
    )
    served = pl.sum_horizontal([(pl.col(c) > 0).cast(pl.Int32) for c in dep])
    rail_days = pl.sum_horizontal([(pl.col(f"rail_{d}") > 0).cast(pl.Int32) for d in days])
    rows = rows.with_columns(
        served.alias("modes"),
        ((pl.col("dep_bus_weekday") == pl.col("dep_weekday")) & (pl.col("dep_weekday") > 0)).alias(
            "bus_only"
        ),
        rail_days.alias("rail_days"),
        *[
            pl.when(pl.col("dep_weekday") > 0)
            .then(pl.col(c) / pl.col("dep_weekday"))
            .otherwise(None)
            .alias(f"share_{m}")
            for c, m in zip(dep, modes, strict=True)
        ],
    ).with_columns(
        ((pl.col("rail_days") > 0) & (pl.col("rail_days") < len(days))).alias("rail_partial"),
    )

    def percentile(expr: pl.Expr) -> pl.Expr:
        return expr.rank("average") / expr.count()

    rows = rows.with_columns(
        (
            (percentile(pl.col("r30")) + percentile(pl.col("r60")) + percentile(pl.col("r90"))) / 3
        ).alias("c_reach"),
        percentile(pl.col("dph_weekday")).alias("c_frequency"),
        percentile(pl.col("modes")).alias("c_modes"),
        percentile(pl.col("hours_weekday")).alias("c_service_hours"),
        # Fewer changes is better; a municipality that reaches no hub at all scores 0 here.
        pl.when(pl.col("hub_changes").is_null())
        .then(0.0)
        .otherwise(percentile(-pl.col("hub_changes")))
        .alias("c_hub_changes"),
    )
    parts = [pl.col(f"c_{c}") for c in COMPONENTS]
    return rows.with_columns((pl.sum_horizontal(parts) * WEIGHT * 100).alias("index")).sort("bfs")


def canton_table(rows: pl.DataFrame, modes: list[str]) -> pl.DataFrame:
    """Per canton: municipalities with service, bus-only and partly-railed ones, the share of
    weekday departures by mode and the median daytime rate of a municipality's best station."""
    dep = [f"dep_{m}_weekday" for m in modes]
    return (
        rows.group_by("canton")
        .agg(
            pl.len().alias("municipalities"),
            pl.col("bus_only").sum().alias("bus_only"),
            pl.col("rail_partial").sum().alias("rail_partial"),
            pl.col("dep_weekday").sum().alias("dep_weekday"),
            *[pl.col(c).sum() for c in dep],
            pl.col("dph_weekday").median().alias("dph_median"),
            pl.col("r60").median().alias("r60_median"),
            pl.col("index").median().alias("index_median"),
        )
        .with_columns(
            *[
                (pl.col(c) / pl.col("dep_weekday")).alias(f"share_{m}")
                for c, m in zip(dep, modes, strict=True)
            ]
        )
        .sort("canton")
    )


def _describe(rows: pl.DataFrame, decile: pl.DataFrame) -> dict[str, object]:
    """What the bottom decile has in common, set against all municipalities."""
    total = rows.height

    def share(frame: pl.DataFrame, expr: pl.Expr) -> float:
        return frame.filter(expr).height / frame.height if frame.height else 0.0

    by_canton = (
        decile.group_by("canton")
        .len()
        .join(rows.group_by("canton").len().rename({"len": "all"}), on="canton")
        .with_columns((pl.col("len") / pl.col("all")).alias("share_of_canton"))
        .sort("len", descending=True)
        .head(8)
    )
    return {
        "municipalities": decile.height,
        "of": total,
        "r60_threshold": decile["r60"].max(),
        "bus_only_share": {
            "decile": share(decile, pl.col("bus_only")),
            "all": share(rows, pl.col("bus_only")),
        },
        "no_hub_within_4h_share": {
            "decile": share(decile, pl.col("hubs_reached") == 0),
            "all": share(rows, pl.col("hubs_reached") == 0),
        },
        "median_departures_per_hour": {
            "decile": decile["dph_weekday"].median(),
            "all": rows["dph_weekday"].median(),
        },
        "within_5_km_of_border_share": {
            "decile": share(decile, pl.col("border_km") <= 5),
            "all": share(rows, pl.col("border_km") <= 5),
        },
        "median_border_km": {
            "decile": decile["border_km"].median(),
            "all": rows["border_km"].median(),
        },
        "by_canton": by_canton.to_dicts(),
    }


def summary(
    rows: pl.DataFrame, cantons: pl.DataFrame, hubs: list[dict[str, object]]
) -> dict[str, object]:
    served = rows.filter(pl.col("dep_weekday") > 0)
    low = served.sort("dph_weekday", "dep_weekday", "bfs").head(15)
    threshold = rows["r60"].quantile(0.1, "lower")
    decile = rows.filter(pl.col("r60") <= threshold)
    keep = ["bfs", "name", "canton", "dph_weekday", "dep_weekday", "r60", "modes", "index"]
    return {
        "municipalities_with_a_station": rows.height,
        "municipalities_with_weekday_service": served.height,
        "hubs": hubs,
        "lowest_frequency": low.select(keep).to_dicts(),
        "bus_only": {
            "municipalities": int(rows["bus_only"].sum()),
            "by_canton": cantons.filter(pl.col("bus_only") > 0)
            .select("canton", "bus_only", "municipalities")
            .sort("bus_only", descending=True)
            .to_dicts(),
        },
        "rail_on_some_days_only": {
            "municipalities": int(rows["rail_partial"].sum()),
            "list": rows.filter(pl.col("rail_partial"))
            .select("bfs", "name", "canton", "rail_days")
            .sort("canton", "name")
            .to_dicts(),
        },
        "bottom_decile": _describe(rows, decile),
        "lowest_index": rows.sort("index", "bfs").head(10).select(keep).to_dicts(),
        "highest_index": rows.sort("index", "bfs", descending=[True, False])
        .head(10)
        .select(keep)
        .to_dicts(),
        "weights": {
            "components": list(COMPONENTS),
            "weight_each": WEIGHT,
            "note": "equal weights; reach is the mean of the percentile ranks of R(30), R(60) and "
            "R(90); a municipality that reaches no hub within four hours scores 0 on hub changes",
        },
    }


def build_frequency(
    version: str,
    days: dict[str, dt.date] | None = None,
    out: Path | None = None,
) -> Path:
    days = days or DAYS
    root = access_root() / version
    out = out or root / "frequency"
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    hourly, modes = hourly_frame(version, days)
    metrics = station_metrics(hourly, modes, list(days))
    baseline = days["weekday"]
    bundle = root / "timetable" / baseline.isoformat()
    base = pl.read_parquet(
        bundle / "stations.parquet", columns=["station_idx", "place_idx", "dest"]
    )
    label = NOON.replace(":", "")
    reach_dir = root / "reachability" / baseline.isoformat() / label
    columns = ["station_idx", "station_name", "lat", "lon", "canton", "in_switzerland"]
    reach = pl.read_parquet(
        reach_dir / "stations.parquet", columns=[*columns, "r30", "r60", "r90"]
    ).filter(pl.col("in_switzerland"))

    places = pl.read_parquet(reach_dir / "places.parquet", columns=["place_idx", "place_name"])
    hub_info = choose_hubs(metrics, base, places)
    ids = hub_info["place_idx"].to_list()
    trips = run_hubs(bundle, ids, tmp / "engine", 12 * 3600)
    reached = (
        trips.filter(pl.col("seconds").is_not_null())
        .group_by("origin_idx")
        .agg(
            pl.len().alias("hubs_reached"),
            pl.col("changes").median().alias("hub_changes"),
            (pl.col("seconds").median() / 60).alias("hub_minutes"),
        )
        .rename({"origin_idx": "station_idx"})
    )
    shutil.rmtree(tmp / "engine")

    stations = (
        reach.join(base, on="station_idx")
        .join(metrics, on="station_idx", how="left")
        .join(reached, on="station_idx", how="left")
        .with_columns(pl.col("hubs_reached").fill_null(0))
    )
    number = pl.selectors.numeric() - pl.selectors.by_name(
        "station_idx", "place_idx", "hub_changes", "hub_minutes", "r30", "r60", "r90", "lat", "lon"
    )
    stations = stations.with_columns(number.fill_null(0)).with_columns(
        locate_municipality(stations["lat"], stations["lon"], stations["in_switzerland"]).alias(
            "bfs"
        ),
        border_km(stations["lat"], stations["lon"]),
    )
    names = pl.DataFrame(
        [(m.bfs, m.name, m.canton) for m in municipalities()],
        schema={"bfs": pl.Int32, "name": pl.String, "canton": pl.String},
        orient="row",
    )
    rows = municipality_table(
        stations.filter(pl.col("bfs").is_not_null()), modes, list(days), names
    )
    cantons = canton_table(rows, modes)
    hub_list = [
        {"place_idx": r["place_idx"], "name": r["place_name"], "departures": r["departures"]}
        for r in hub_info.iter_rows(named=True)
    ]

    hourly.write_parquet(tmp / "hourly.parquet")
    stations.write_parquet(tmp / "stations.parquet")
    rows.write_parquet(tmp / "municipalities.parquet")
    cantons.write_parquet(tmp / "cantons.parquet")
    (tmp / "hubs.json").write_text(json.dumps(hub_list, indent=1, ensure_ascii=False) + "\n")
    found = summary(rows, cantons, hub_list)
    (tmp / "summary.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Frequency, mode dependency and underserved places"
    )
    parser.add_argument("--version", default=None, help="snapshot; default: the newest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    version = args.version or sorted(p.name for p in access_root().iterdir() if p.is_dir())[-1]
    print(build_frequency(version))


if __name__ == "__main__":
    main()
