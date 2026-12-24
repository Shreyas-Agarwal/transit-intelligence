"""Multimodal dependency: the network without a mode (Sprint 08, Objective 7).

A counterfactual, not a forecast: nobody removes every bus at once. It takes the reachability
datasets of the weekday at 12:00 with every mode and with one removed (`access_dataset --without`),
and the engine's account of the journeys behind them (`access modes`), and derives

* **dependency:** per station and canton, R with and without each mode, and the share of the reach
  that is lost. A mode that many journeys use can still cost little when others replace it;
  Most destinations are bus stops, which go when the bus goes, so the loss is also given over the
  places that keep a service (`kept`): what the mode does for getting to the others;
* **the bus as a feeder:** places that get to a rail station by bus within 15 minutes, and the
  share of journeys with a train that start on a bus;
* **journeys with more than one mode,** among the earliest journeys within 60 minutes;
* **places far from the railway,** and places that live off a ferry or a cable car;
* **interchanges:** the places where the journeys switch mode most.

Written to `data/silver/<source_id>/access/<snapshot>/modes/`: `stations.parquet`,
`places.parquet`, `cantons.parquet`, `interchanges.parquet` and `summary.json`.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import subprocess
from pathlib import Path

import polars as pl

from .access_dataset import (
    BASELINE_DEPART,
    REMOVALS,
    TAUS,
    AccessCheckError,
    dataset_label,
    engine_binary,
)
from .access_temporal import DAYS, FLOOR
from .silver_paths import access_root

logger = logging.getLogger(__name__)

#: A bus that gets to a train within this is a feeder.
FEEDER_S = 15 * 60
#: A place with no rail station within this is far from the railway.
FAR_S = 30 * 60
#: Losing at least this share of R(60) is depending on the mode.
DEPENDS = 0.5


def run_modes(timetable: Path, out: Path, depart: int) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The engine's journeys per origin, and its switches of mode per place."""
    subprocess.run(
        [str(engine_binary()), "modes", str(timetable), "--out", str(out), "--depart", str(depart)],
        check=True,
        capture_output=True,
    )
    return pl.read_parquet(out / "journeys.parquet"), pl.read_parquet(out / "switches.parquet")


def reach_with_and_without(folder: Path, depart: int) -> pl.DataFrame:
    """One row per station in Switzerland: R and the typical reach with every mode, and with each
    one removed (`_no_<mode>`), and the share of R(60) lost (`lost_<mode>`, null where R(60) is 0).
    Taking a mode out can never add a place; if it does, nothing is returned."""
    counts = [f"{kind}{tau}" for kind in ("r", "typical") for tau in TAUS]
    names = ["station_idx", "station_name", "lat", "lon", "canton", "place_idx"]
    out = pl.read_parquet(
        folder / dataset_label(depart) / "stations.parquet",
        columns=[*names, "in_switzerland", *counts],
    )
    out = out.filter(pl.col("in_switzerland")).drop("in_switzerland")
    for mode in REMOVALS:
        path = folder / dataset_label(depart, mode) / "stations.parquet"
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing: run access_dataset --without {mode}")
        fewer = pl.read_parquet(path, columns=["station_idx", *counts])
        out = out.join(
            fewer.rename({c: f"{c}_no_{mode}" for c in counts}), on="station_idx", how="left"
        )
        wrong = out.filter(
            pl.any_horizontal(
                (pl.col(f"{c}_no_{mode}") > pl.col(c)) | pl.col(f"{c}_no_{mode}").is_null()
                for c in counts
            )
        )
        if wrong.height:
            raise AccessCheckError(
                f"{wrong.height} stations reach more without {mode} than with it, or are missing"
            )
    return out.with_columns(
        pl.when(pl.col("r60") > 0)
        .then(1 - pl.col(f"r60_no_{mode}") / pl.col("r60"))
        .alias(f"lost_{mode}")
        for mode in REMOVALS
    ).sort("station_idx")


def kept_places(timetable: Path, modes: list[str]) -> pl.DataFrame:
    """Per place with a service, whether any is left when each mode is removed (`kept_<mode>`)."""
    calls = (
        pl.read_parquet(timetable / "trips.parquet", columns=["route_key", "mode"])
        .unique()
        .join(pl.read_parquet(timetable / "routes.parquet"), on="route_key")
        .join(pl.read_parquet(timetable / "stations.parquet"), on="station_idx")
        .select("place_idx", pl.col("mode").replace_strict(dict(enumerate(modes))).alias("mode"))
    )
    return (
        calls.group_by("place_idx")
        .agg(
            (~pl.col("mode").is_in(list(removed))).any().alias(f"kept_{m}")
            for m, removed in REMOVALS.items()
        )
        .sort("place_idx")
    )


def loss_to_kept(folder: Path, depart: int, kept: pl.DataFrame) -> dict[str, dict[str, float]]:
    """For each removed mode, the Swiss places that keep a service, and the share of the (origin,
    place) pairs within 60 minutes that is lost among them. Origins are all stations."""
    columns = ["place_idx", "in_switzerland", "a60"]
    base = (
        pl.read_parquet(folder / dataset_label(depart) / "places.parquet", columns=columns)
        .filter(pl.col("in_switzerland"))
        .join(kept, on="place_idx")
    )
    out = {}
    for m in REMOVALS:
        fewer = pl.read_parquet(
            folder / dataset_label(depart, m) / "places.parquet", columns=["place_idx", "a60"]
        ).rename({"a60": "without"})
        still = base.filter(pl.col(f"kept_{m}")).join(fewer, on="place_idx")
        pairs, left = int(still["a60"].sum()), int(still["without"].sum())
        out[m] = {
            "places_kept": still.height,
            "places_served": base.height,
            "pairs_lost_to_kept": 1 - left / pairs if pairs else 0.0,
        }
    return out


def place_table(stations: pl.DataFrame, kept: pl.DataFrame) -> pl.DataFrame:
    """One row per place: its best station's reach, its shortest way to the railway, and whether a
    bus feeds it. A place that walks to a train within the feeder time is not fed by a bus."""
    reach = ["r60", *[f"r60_no_{m}" for m in REMOVALS]]
    ways = ["rail_any_s", "rail_bus_s", "rail_walk_s"]
    near_on_foot = pl.col("rail_walk_s").fill_null(FAR_S * 10) <= FEEDER_S
    return (
        stations.sort("r60", "station_idx", descending=[True, False])
        .group_by("place_idx", maintain_order=True)
        .agg(
            pl.col("station_name").first(),
            pl.col("canton").first(),
            *[pl.col(c).max() for c in reach],
            *[pl.col(c).min() for c in ways],
        )
        .with_columns(
            near_on_foot.alias("rail_on_foot"),
            (~near_on_foot & (pl.col("rail_bus_s").fill_null(FAR_S * 10) <= FEEDER_S)).alias(
                "bus_feeder"
            ),
            (pl.col("rail_any_s").fill_null(FAR_S * 10) > FAR_S).alias("far_from_rail"),
            *[
                ((pl.col("r60") > 0) & (pl.col(f"r60_no_{m}") <= (1 - DEPENDS) * pl.col("r60")))
                .fill_null(False)
                .alias(f"depends_{m}")
                for m in REMOVALS
            ],
        )
        .join(kept, on="place_idx", how="left")
        .with_columns(pl.col(f"kept_{m}").fill_null(False) for m in REMOVALS)
        .sort("place_idx")
    )


def canton_table(stations: pl.DataFrame, places: pl.DataFrame, modes: list[str]) -> pl.DataFrame:
    """Per canton ('CH' is the country): the median R(60) with and without each mode, the share of
    all reachable pairs lost, what the journeys use, and how the places get to the railway."""

    def scoped(frame: pl.DataFrame, exprs: list[pl.Expr]) -> pl.DataFrame:
        whole = frame.select(pl.lit("CH").alias("canton"), *exprs)
        each = frame.filter(pl.col("canton").is_not_null()).group_by("canton").agg(*exprs)
        return pl.concat([whole, each.select(whole.columns)])

    def share(part: str, whole: str) -> pl.Expr:
        return pl.col(part).sum() / pl.col(whole).sum()

    reach = scoped(
        stations,
        [
            pl.len().alias("stations"),
            pl.col("r60").median().alias("median_r60"),
            (pl.col("r60") < FLOOR).mean().alias("under_floor"),
            *[pl.col(f"r60_no_{m}").median().alias(f"median_r60_no_{m}") for m in REMOVALS],
            *[
                (pl.col(f"r60_no_{m}") < FLOOR).mean().alias(f"under_floor_no_{m}")
                for m in REMOVALS
            ],
            *[
                (1 - share(f"typical60_no_{m}", "typical60")).alias(f"pairs_lost_{m}")
                for m in REMOVALS
            ],
            *[share(f"uses_{m}", "journeys").alias(f"uses_{m}") for m in modes],
            share("multimodal", "journeys").alias("multimodal"),
            share("with_rail", "journeys").alias("with_rail"),
            share("bus_then_rail", "with_rail").alias("bus_then_rail"),
        ],
    )
    ways = scoped(
        places,
        [
            pl.len().alias("places"),
            *[pl.col(c).mean() for c in ("rail_on_foot", "bus_feeder", "far_from_rail")],
        ],
    )
    return reach.join(ways, on="canton").sort("canton")


def interchange_table(switches: pl.DataFrame, places: pl.DataFrame) -> pl.DataFrame:
    """Per place: how often the journeys switch mode there, and the commonest pair of modes
    (either way round)."""
    pairs = (
        switches.with_columns(
            pl.concat_list("left", "boarded").list.sort().list.join("–").alias("pair")
        )
        .group_by("place_idx", "pair")
        .agg(pl.col("switches").sum())
        .sort("switches", "pair", descending=[True, False])
    )
    return (
        pairs.group_by("place_idx", maintain_order=True)
        .agg(
            pl.col("switches").sum().alias("total"),
            pl.col("pair").first().alias("main_pair"),
            (pl.col("switches").first() / pl.col("switches").sum()).alias("main_share"),
        )
        .join(places, on="place_idx")
        .with_columns((pl.col("total") / pl.col("total").sum()).alias("share"))
        .sort("total", "place_idx", descending=[True, False])
    )


def summary(
    stations: pl.DataFrame,
    places: pl.DataFrame,
    cantons: pl.DataFrame,
    interchanges: pl.DataFrame,
    modes: list[str],
    to_kept: dict[str, dict[str, float]],
) -> dict[str, object]:
    """The findings, as numbers a note can quote."""
    country = cantons.filter(pl.col("canton") == "CH").to_dicts()[0]
    each = cantons.filter(pl.col("canton") != "CH")
    served = stations.filter(pl.col("r60") > 0)
    return {
        "journeys": int(stations["journeys"].sum()),
        "stations": stations.height,
        "places": places.height,
        "floor": FLOOR,
        "median_r60": country["median_r60"],
        "uses": {m: country[f"uses_{m}"] for m in modes},
        "multimodal": country["multimodal"],
        "with_rail": country["with_rail"],
        "bus_then_rail": country["bus_then_rail"],
        "without": {
            m: {
                "modes": list(REMOVALS[m]),
                "median_r60": country[f"median_r60_no_{m}"],
                "pairs_lost": country[f"pairs_lost_{m}"],
                **to_kept[m],
                "median_station_loss": served[f"lost_{m}"].median(),
                "stations_cut_off": int((served[f"r60_no_{m}"] == 0).sum()),
                "stations_losing_half": int((served[f"lost_{m}"] >= DEPENDS).sum()),
                "cantons_most": each.sort(f"pairs_lost_{m}", "canton", descending=[True, False])
                .head(5)
                .select("canton", pl.col(f"pairs_lost_{m}").alias("pairs_lost"))
                .to_dicts(),
            }
            for m in REMOVALS
        },
        "railway": {
            "on_foot_15": int(places["rail_on_foot"].sum()),
            "by_bus_15": int(places["bus_feeder"].sum()),
            "by_bus_30": places.filter(
                ~pl.col("rail_on_foot") & (pl.col("rail_bus_s") <= FAR_S)
            ).height,
            "none_within_30": int(places["far_from_rail"].sum()),
            "none_within_30_by_canton": places.filter(pl.col("far_from_rail"))
            .group_by("canton")
            .len("places")
            .join(places.group_by("canton").len("of"), on="canton")
            .sort("places", "canton", descending=[True, False])
            .head(8)
            .to_dicts(),
        },
        "places_that_depend": {
            m: {
                "places": int(places[f"depends_{m}"].sum()),
                "with_no_other_service": places.filter(
                    pl.col(f"depends_{m}") & ~pl.col(f"kept_{m}")
                ).height,
                "by_canton": places.filter(pl.col(f"depends_{m}"))
                .group_by("canton")
                .len("places")
                .sort("places", "canton", descending=[True, False])
                .head(6)
                .to_dicts(),
                # A stop with no other service is cut off by definition; these keep one.
                "largest_with_other_service": places.filter(
                    pl.col(f"depends_{m}") & pl.col(f"kept_{m}")
                )
                .sort("r60", "place_idx", descending=[True, False])
                .head(8)
                .select("station_name", "canton", "r60", pl.col(f"r60_no_{m}").alias("without"))
                .to_dicts(),
            }
            for m in ("ferry", "cable")
        },
        "interchanges": interchanges.head(15)
        .select("place_name", "canton", "total", "share", "main_pair", "main_share")
        .to_dicts(),
    }


def build_modes(version: str, date: dt.date | None = None, out: Path | None = None) -> Path:
    date = date or DAYS["weekday"]
    depart = BASELINE_DEPART
    root = access_root() / version
    timetable = root / "timetable" / date.isoformat()
    folder = root / "reachability" / date.isoformat()
    out = out or root / "modes"
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    reach = reach_with_and_without(folder, depart)
    modes: list[str] = json.loads((timetable / "meta.json").read_text())["modes"]
    journeys, switches = run_modes(timetable, tmp / "engine", depart)
    shutil.rmtree(tmp / "engine")
    stations = reach.join(journeys, left_on="station_idx", right_on="origin_idx")
    names = pl.read_parquet(
        folder / dataset_label(depart) / "places.parquet",
        columns=["place_idx", "place_name", "canton"],
    )
    kept = kept_places(timetable, modes)
    places = place_table(stations, kept)
    cantons = canton_table(stations, places, modes)
    interchanges = interchange_table(switches, names)

    stations.write_parquet(tmp / "stations.parquet")
    places.write_parquet(tmp / "places.parquet")
    cantons.write_parquet(tmp / "cantons.parquet")
    interchanges.write_parquet(tmp / "interchanges.parquet")
    found = {
        "date": date.isoformat(),
        **summary(
            stations, places, cantons, interchanges, modes, loss_to_kept(folder, depart, kept)
        ),
    }
    (tmp / "summary.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Reachability without each mode, and its journeys")
    parser.add_argument("--version", default=None, help="snapshot; default: the newest")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    version = args.version or sorted(p.name for p in access_root().iterdir() if p.is_dir())[-1]
    print(build_modes(version))


if __name__ == "__main__":
    main()
