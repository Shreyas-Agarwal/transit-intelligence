"""Corridor closures, service cuts and lost interchanges (Sprint 08, Objective 8).

What a scenario takes out of one date's timetable is decided here and written as one
`disruption.json` for the engine: the trips that are cancelled and the stations where no change is
possible. The engine knows no more than that. The model and its limits are in ADR 0025: a trip is
cancelled whole, nothing replaces it, and nothing is said about dispatching or recovery, so every
loss is an upper bound.

* **A corridor** between two stations is the set of rail links that belong to it: a link (two
  stations a train calls at one after the other) belongs if at least `SHARE` of the trains over it
  call at both ends of the corridor. Every train over such a link is cancelled, in both directions.
  A line without a call in between, such as the Gotthard base tunnel, is given as a list of links.
* **A service cut** removes a line, or every second trip of a group of lines.
* **An interchange** that is unavailable allows no change of vehicle, but can still be the start or
  the end of a journey, or be ridden through.

`uv run python -m ingestion.transform.access_closures` runs them all and writes
`data/silver/<source_id>/access/<snapshot>/closures/`: a folder per scenario with the engine's
tables and a `summary.json`, `alternatives.parquet` (each station without its busiest link),
`stations.parquet` (R(60) of each station in each scenario) and `summary.json`.
`--between "Basel SBB" "Olten"` or `--link "A" "B"` (repeatable) runs one closure of your own and
prints what it does.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import polars as pl

from .access_dataset import (
    BASELINE_DEPART,
    AccessCheckError,
    build_dataset,
    dataset_label,
    engine_binary,
)
from .access_temporal import DAYS
from .silver_paths import access_root, graph_root, silver_root

logger = logging.getLogger(__name__)

#: A link belongs to a corridor if at least this share of its trains call at both ends.
SHARE = 0.75
#: Losing at least this share of R(60) counts as losing half.
HALF = 0.5
INTERCHANGES = 10
TOP = 8

Kind = Literal["corridor", "service", "interchange"]
Link = tuple[int, int]


@dataclass(frozen=True)
class Scenario:
    slug: str
    kind: Kind
    name: str
    #: The two ends of a corridor.
    between: tuple[str, str] | None = None
    #: Or its links, by station names.
    links: tuple[tuple[str, str], ...] = ()
    #: A line to remove: operator, number, and a station it calls at.
    line: tuple[str, str, str] | None = None
    #: The lines of an operator and mode that lose every second trip.
    halved: tuple[str, str] | None = None
    #: Stations (`station_idx`) where no change is possible.
    no_change: tuple[int, ...] = ()


CORRIDORS: tuple[Scenario, ...] = (
    Scenario("zurich-winterthur", "corridor", "Zürich–Winterthur", ("Zürich HB", "Winterthur")),
    Scenario("basel-olten", "corridor", "Basel–Olten", ("Basel SBB", "Olten")),
    Scenario("bern-olten", "corridor", "Bern–Olten", ("Bern", "Olten")),
    Scenario("bern-thun", "corridor", "Bern–Thun", ("Bern", "Thun")),
    Scenario("bern-fribourg", "corridor", "Bern–Fribourg", ("Bern", "Fribourg/Freiburg")),
    Scenario("lausanne-geneve", "corridor", "Lausanne–Genève", ("Lausanne", "Genève")),
    Scenario("zurich-zug", "corridor", "Zürich–Zug", ("Zürich HB", "Zug")),
    Scenario(
        "winterthur-st-gallen", "corridor", "Winterthur–St. Gallen", ("Winterthur", "St. Gallen")
    ),
    Scenario("lotschberg", "corridor", "Lötschberg (Spiez–Visp)", ("Spiez", "Visp")),
    Scenario(
        "gotthard-base-tunnel",
        "corridor",
        "Gotthard base tunnel",
        links=(
            ("Arth-Goldau", "Bellinzona"),
            ("Altdorf UR", "Bellinzona"),
            ("Altdorf UR", "Biasca"),
        ),
    ),
)
SERVICES: tuple[Scenario, ...] = (
    Scenario(
        "postauto-81",
        "service",
        "PostAuto 81 (Chur–Flims–Falera) removed",
        line=("PostAuto AG", "81", "Flims Dorf, Post"),
    ),
    Scenario(
        "vbz-trams-halved",
        "service",
        "Every second Zürich tram removed",
        halved=("Verkehrsbetriebe Zürich", "tram"),
    ),
)
#: The first corridor is also run in the evening peak and on a Saturday.
MORE_TIMES: tuple[tuple[str, dt.date, int], ...] = (
    ("weekday 18:00", DAYS["weekday"], 18 * 3600),
    ("saturday 12:00", DAYS["saturday"], 12 * 3600),
)


def slugify(name: str) -> str:
    plain = (
        unicodedata.normalize("NFKD", name.replace("–", "-"))
        .encode("ascii", "ignore")
        .decode()
        .lower()
    )
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")


def _pair(a: int, b: int) -> Link:
    return (a, b) if a < b else (b, a)


def _links(stops: list[int]) -> set[Link]:
    return {_pair(a, b) for a, b in zip(stops, stops[1:], strict=False) if a != b}


@dataclass(frozen=True)
class Service:
    """One date's timetable, as the closures need it."""

    #: `row` (in `trips.parquet`), `route_key`, `mode` (name), `trip_id`, `day_shift`, `first`.
    trips: pl.DataFrame
    #: Station indices of each route, in order.
    stops: dict[int, list[int]]
    names: dict[int, str]
    ids: dict[str, int] = field(init=False)

    def __post_init__(self) -> None:
        ids: dict[str, int] = {}
        for idx, name in self.names.items():
            # A name shared by two stations says neither.
            ids[name] = -1 if name in ids else idx
        object.__setattr__(self, "ids", ids)

    def station(self, name: str) -> int:
        idx = self.ids.get(name)
        if idx is None:
            close = [n for n in self.ids if name.lower() in n.lower()][:5]
            raise ValueError(f"no station called {name!r}; similar: {', '.join(close) or 'none'}")
        if idx < 0:
            raise ValueError(f"several stations are called {name!r}")
        return idx

    def rail(self) -> list[tuple[int, list[int]]]:
        """The trains on the timetable, as (number of trips, stops) per route."""
        per_route = self.trips.filter(pl.col("mode") == "rail").group_by("route_key").len()
        return [(n, self.stops[key]) for key, n in per_route.iter_rows()]


def load_service(version: str, date: dt.date) -> Service:
    folder = access_root() / version / "timetable" / date.isoformat()
    modes: list[str] = json.loads((folder / "meta.json").read_text())["modes"]
    trips = (
        pl.read_parquet(
            folder / "trips.parquet",
            columns=["route_key", "mode", "trip_id", "day_shift", "departure_secs"],
        )
        .with_row_index("row")
        .with_columns(
            pl.col("mode").replace_strict(dict(enumerate(modes)), return_dtype=pl.String),
            pl.col("departure_secs").list.first().alias("first"),
        )
        .drop("departure_secs")
    )
    stops = (
        pl.read_parquet(folder / "routes.parquet")
        .sort("route_key", "position")
        .group_by("route_key", maintain_order=True)
        .agg("station_idx")
    )
    names = pl.read_parquet(folder / "stations.parquet").join(
        pl.read_parquet(
            graph_root() / version / "nodes.parquet", columns=["station_id", "station_name"]
        ),
        on="station_id",
    )
    return Service(
        trips=trips,
        stops=dict(stops.iter_rows()),
        names=dict(names.select("station_idx", "station_name").iter_rows()),
    )


def corridor_links(service: Service, a: int, b: int, share: float = SHARE) -> set[Link]:
    """The rail links of the corridor between two stations (see the module's text)."""
    through: Counter[Link] = Counter()
    trains: Counter[Link] = Counter()
    for n, stops in service.rail():
        for link in _links(stops):
            trains[link] += n
        if a in stops and b in stops:
            i, j = sorted((stops.index(a), stops.index(b)))
            for link in _links(stops[i : j + 1]):
                through[link] += n
    return {link for link, n in through.items() if n >= share * trains[link]}


def trips_over(service: Service, links: Iterable[Link]) -> list[int]:
    """The rows of the trains that run over any of the links, in either direction."""
    wanted = set(links)
    routes = [key for key, stops in service.stops.items() if _links(stops) & wanted]
    return (
        service.trips.filter((pl.col("mode") == "rail") & pl.col("route_key").is_in(routes))["row"]
        .sort()
        .to_list()
    )


def direct_trains(service: Service, a: int, b: int) -> set[int]:
    routes = [key for key, stops in service.stops.items() if a in stops and b in stops]
    return set(
        service.trips.filter((pl.col("mode") == "rail") & pl.col("route_key").is_in(routes))[
            "row"
        ].to_list()
    )


def _lines(service: Service, version: str) -> pl.DataFrame:
    """The trips with their operator and line number."""
    static = silver_root() / version
    routes = pl.read_parquet(
        static / "routes.parquet", columns=["route_id", "agency_id", "route_short_name", "line_key"]
    )
    agencies = pl.read_parquet(static / "agencies.parquet", columns=["agency_id", "agency_name"])
    of_trip = pl.read_parquet(static / "trips.parquet", columns=["trip_id", "route_id"])
    return (
        service.trips.join(of_trip, on="trip_id")
        .join(routes, on="route_id")
        .join(agencies, on="agency_id")
    )


def line_trips(
    service: Service, lines: pl.DataFrame, operator: str, number: str, calls_at: int
) -> list[int]:
    """The trips of the line with this number that calls at the station. An operator can use a
    number in several regions, so only patterns that hang together by shared stations count."""
    numbered = lines.filter(
        (pl.col("agency_name") == operator) & (pl.col("route_short_name") == number)
    )
    left = {key: set(service.stops[key]) for key in numbered["route_key"].unique().to_list()}
    area, line = {calls_at}, set[int]()
    while near := {key for key, stops in left.items() if stops & area}:
        line |= near
        area |= {s for key in near for s in left.pop(key)}
    return numbered.filter(pl.col("route_key").is_in(line))["row"].sort().to_list()


def every_second(lines: pl.DataFrame, operator: str, mode: str) -> list[int]:
    """Every second trip of each line and stop pattern, by departure; the first one runs."""
    return (
        lines.filter((pl.col("agency_name") == operator) & (pl.col("mode") == mode))
        .sort("first", "row")
        .with_columns(pl.int_range(pl.len()).over("line_key", "route_key").alias("turn"))
        .filter(pl.col("turn") % 2 == 1)["row"]
        .sort()
        .to_list()
    )


@dataclass(frozen=True)
class TakenOut:
    trips: int
    cancelled: list[int]
    no_change: list[int]
    links: list[Link]

    def write(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "disruption.json"
        body = {"trips": self.trips, "cancelled": self.cancelled, "no_change": self.no_change}
        path.write_text(json.dumps(body) + "\n")
        return path


def take_out(scenario: Scenario, service: Service, version: str) -> TakenOut:
    """What a scenario removes from a date's timetable. A scenario that removes nothing, or leaves
    a direct train on the corridor it closes, is refused."""
    links: set[Link] = set()
    cancelled: list[int] = []
    if scenario.between:
        a, b = (service.station(n) for n in scenario.between)
        links = corridor_links(service, a, b)
        cancelled = trips_over(service, links)
        left = direct_trains(service, a, b) - set(cancelled)
        if left:
            raise AccessCheckError(
                f"{scenario.name}: {len(left)} direct trains run only over links they share with "
                "others; name the links to close instead"
            )
    elif scenario.links:
        links = {_pair(service.station(a), service.station(b)) for a, b in scenario.links}
        cancelled = trips_over(service, links)
    elif scenario.line:
        operator, number, calls_at = scenario.line
        lines = _lines(service, version)
        cancelled = line_trips(service, lines, operator, number, service.station(calls_at))
    elif scenario.halved:
        cancelled = every_second(_lines(service, version), *scenario.halved)
    if not cancelled and not scenario.no_change:
        raise AccessCheckError(f"{scenario.name} takes nothing out of the timetable")
    return TakenOut(service.trips.height, cancelled, list(scenario.no_change), sorted(links))


def run_compare(
    timetable: Path, folders: list[Path], depart: int, changes: Path | None = None
) -> None:
    """Writes the engine's tables into each folder, which holds a `disruption.json`."""
    subprocess.run(
        [
            str(engine_binary()),
            "compare",
            str(timetable),
            *map(str, folders),
            "--depart",
            str(depart),
            *(["--changes", str(changes)] if changes else []),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def quantile(extra: pl.DataFrame, q: float) -> int | None:
    """The minutes under or at which a share `q` of the journeys fall (`minutes`, `journeys`)."""
    extra = extra.sort("minutes")
    total = int(extra["journeys"].sum())
    if not total:
        return None
    found = extra.filter(pl.col("journeys").cum_sum() >= q * total)
    return int(found["minutes"][0])


def _effect() -> list[pl.Expr]:
    journeys = pl.col("journeys").sum()
    return [
        pl.len().alias("stations"),
        journeys.alias("journeys"),
        (pl.col("lost").sum() / journeys).fill_nan(0.0).alias("lost"),
        (pl.col("diverted").sum() / journeys).fill_nan(0.0).alias("diverted"),
        (pl.col("later").sum() / journeys).fill_nan(0.0).alias("later"),
        pl.col("r60").median().alias("median_r60"),
        pl.col("r60_after").median().alias("median_r60_after"),
        (1 - pl.col("r60_after").sum() / pl.col("r60").sum()).fill_nan(0.0).alias("r60_lost"),
    ]


def canton_table(origins: pl.DataFrame) -> pl.DataFrame:
    """Per canton ('CH' is the country), the journeys lost and diverted and the fall of R(60)."""
    whole = origins.select(pl.lit("CH").alias("canton"), *_effect())
    each = origins.filter(pl.col("canton").is_not_null()).group_by("canton").agg(*_effect())
    return pl.concat([whole, each.select(whole.columns)]).sort("canton")


def gains(table: pl.DataFrame, top: int = TOP) -> pl.DataFrame:
    """The rows the diverted journeys use more than before, the largest gain first."""
    keys = [c for c in table.columns if c.endswith("_idx")]
    gain = pl.col("after").cast(pl.Int64) - pl.col("before").cast(pl.Int64)
    return (
        table.with_columns(gain.alias("gain"))
        .filter(pl.col("gain") > 0)
        .sort("gain", *keys, descending=[True, *(False for _ in keys)])
        .head(top)
    )


def describe(
    folder: Path, taken: TakenOut, stations: pl.DataFrame, names: dict[int, str]
) -> dict[str, object]:
    """What the engine found for one scenario, as numbers a note can quote."""
    origins = pl.read_parquet(folder / "origins.parquet").join(
        stations, left_on="origin_idx", right_on="station_idx", how="left"
    )
    extra = pl.read_parquet(folder / "extra.parquet")
    cantons = canton_table(origins)
    cantons.write_parquet(folder / "cantons.parquet")
    country = cantons.filter(pl.col("canton") == "CH").to_dicts()[0]
    reach = origins.filter(pl.col("r60") > 0)
    later = extra.filter(pl.col("minutes") > 0)
    name = pl.col("a_idx").replace_strict(names, return_dtype=pl.String, default=None)
    links = gains(pl.read_parquet(folder / "links.parquet")).select(
        name.alias("a"),
        pl.col("b_idx").replace_strict(names, return_dtype=pl.String, default=None).alias("b"),
        "mode",
        "before",
        "after",
        "gain",
    )
    changes = gains(pl.read_parquet(folder / "changes.parquet")).select(
        pl.col("station_idx").replace_strict(names, return_dtype=pl.String).alias("station"),
        "before",
        "after",
        "gain",
    )
    return {
        "cancelled_trips": len(taken.cancelled),
        "closed_links": [[names[a], names[b]] for a, b in taken.links],
        "no_change_at": [names[s] for s in taken.no_change],
        **{k: v for k, v in country.items() if k != "canton"},
        "extra_minutes": {
            "diverted": {f"p{q}": quantile(extra, q / 100) for q in (50, 90)},
            "later": {f"p{q}": quantile(later, q / 100) for q in (50, 90)},
        },
        "stations_losing_half": reach.filter(
            pl.col("r60_after") <= (1 - HALF) * pl.col("r60")
        ).height,
        "stations_cut_off": reach.filter(pl.col("r60_after") == 0).height,
        "cantons_most": cantons.filter(pl.col("canton") != "CH")
        .sort("r60_lost", "canton", descending=[True, False])
        .head(5)
        .select("canton", "r60_lost", "lost", "diverted")
        .to_dicts(),
        "stations_most": reach.with_columns((pl.col("r60") - pl.col("r60_after")).alias("fall"))
        .sort("fall", "origin_idx", descending=[True, False])
        .head(TOP)
        .select("station_name", "canton", "r60", "r60_after")
        .to_dicts(),
        "links_most": links.to_dicts(),
        "changes_most": changes.to_dicts(),
    }


def alternatives(raw: pl.DataFrame, stations: pl.DataFrame, names: dict[int, str]) -> pl.DataFrame:
    """Per Swiss station with any reach: its busiest link, and R(60) without it."""
    return (
        raw.join(stations, left_on="origin_idx", right_on="station_idx")
        .filter(pl.col("r60") > 0)
        .with_columns(
            pl.col("link_idx").replace_strict(names, return_dtype=pl.String).alias("link_to"),
            (1 - pl.col("r60_without") / pl.col("r60")).alias("lost"),
            # Where every trip uses the link, the closure is the end of the service by definition.
            (pl.col("trips") == pl.col("trips_all")).alias("only_link"),
        )
        .sort("origin_idx")
    )


def summarise_alternatives(table: pl.DataFrame) -> dict[str, object]:
    figures = [
        pl.len().alias("stations"),
        (pl.col("lost") > HALF).sum().alias("losing_over_half"),
        (pl.col("r60_without") == 0).sum().alias("cut_off"),
        pl.col("only_link").sum().alias("only_link"),
        ((pl.col("lost") > HALF) & ~pl.col("only_link")).sum().alias("losing_over_half_with_other"),
        pl.col("lost").median().alias("median_lost"),
    ]
    each = table.filter(pl.col("canton").is_not_null()).group_by("canton").agg(*figures)
    return {
        **table.select(*figures).to_dicts()[0],
        "cantons": each.with_columns(
            (pl.col("losing_over_half") / pl.col("stations")).alias("share")
        )
        .sort("share", "canton", descending=[True, False])
        .to_dicts(),
    }


def interchange_scenarios(
    changes: pl.DataFrame, central: pl.DataFrame, names: dict[int, str], top: int = INTERCHANGES
) -> tuple[list[Scenario], list[dict[str, object]]]:
    """The `top` stations by betweenness and the `top` by changes made, without repeats, and the
    rank of each in both lists. Both tables hold `station_idx` and a value, Swiss stations only."""

    def ranks(table: pl.DataFrame, value: str) -> dict[int, int]:
        order = table.sort(value, "station_idx", descending=[True, False])["station_idx"]
        return {int(s): i + 1 for i, s in enumerate(order)}

    by_changes, by_centrality = ranks(changes, "changes"), ranks(central, "betweenness")
    chosen = [s for s, r in by_centrality.items() if r <= top]
    chosen += [s for s, r in by_changes.items() if r <= top and s not in chosen]
    scenarios = [
        Scenario(f"no-change-{slugify(names[s])}", "interchange", names[s], no_change=(s,))
        for s in chosen
    ]
    about: list[dict[str, object]] = [
        {"rank_betweenness": by_centrality.get(s), "rank_changes": by_changes.get(s)}
        for s in chosen
    ]
    return scenarios, about


def _stations(version: str, date: dt.date, depart: int) -> pl.DataFrame:
    """The origins the engine compares: stations of the places that count as destinations. (One
    Swiss station belongs to a place whose centre is abroad, and is left out.)"""
    root = access_root() / version
    counted = pl.read_parquet(
        root / "timetable" / date.isoformat() / "stations.parquet", columns=["station_idx", "dest"]
    ).filter(pl.col("dest"))
    path = root / "reachability" / date.isoformat() / dataset_label(depart) / "stations.parquet"
    return (
        pl.read_parquet(path)
        .join(counted.select("station_idx"), on="station_idx", how="semi")
        .select("station_idx", "station_id", "station_name", "canton", pl.col("r60").alias("base"))
    )


def _run(
    scenarios: list[Scenario],
    service: Service,
    version: str,
    date: dt.date,
    depart: int,
    root: Path,
    changes: Path | None = None,
) -> dict[str, dict[str, object]]:
    """Runs scenarios on one date and time; returns what each does, by slug."""
    timetable = access_root() / version / "timetable" / date.isoformat()
    stations = _stations(version, date, depart)
    taken = {s.slug: take_out(s, service, version) for s in scenarios}
    for slug, what in taken.items():
        what.write(root / slug)
    run_compare(timetable, [root / slug for slug in taken], depart, changes)
    out: dict[str, dict[str, object]] = {}
    for scenario in scenarios:
        folder = root / scenario.slug
        check_baseline(pl.read_parquet(folder / "origins.parquet"), stations)
        found = {
            "slug": scenario.slug,
            "kind": scenario.kind,
            "name": scenario.name,
            "date": date.isoformat(),
            "depart_secs": depart,
            **describe(folder, taken[scenario.slug], stations.drop("base"), service.names),
        }
        (folder / "summary.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
        out[scenario.slug] = found
    return out


def check_baseline(origins: pl.DataFrame, stations: pl.DataFrame) -> None:
    """The undisturbed R(60) must be the one the dataset has, and no closure may add to it."""
    both = origins.join(stations, left_on="origin_idx", right_on="station_idx", how="full")
    wrong = both.filter(pl.col("r60").ne_missing(pl.col("base")))
    if wrong.height:
        raise AccessCheckError(f"R(60) differs from the dataset at {wrong.height} stations")
    if origins.filter(
        pl.any_horizontal(pl.col(f"r{t}_after") > pl.col(f"r{t}") for t in (30, 60, 90))
    ).height:
        raise AccessCheckError("a station reaches more with the disruption than without it")


def example_journeys(
    service: Service, timetable: Path, disruption: Path, a: str, b: str, depart: int
) -> list[dict[str, object]]:
    """The earliest journey each way at the first departure, before and after."""

    def minutes(start: str, end: str, extra: list[str]) -> float | None:
        ends = ["--from", str(service.station(start)), "--to", str(service.station(end))]
        done = subprocess.run(
            [
                str(engine_binary()),
                "journey",
                str(timetable),
                *ends,
                "--depart",
                str(depart),
                *extra,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        first = json.loads(done.stdout.splitlines()[0])
        return (first["arrival"] - depart) / 60 if first["reached"] else None

    return [
        {
            "from": x,
            "to": y,
            "minutes": minutes(x, y, []),
            "minutes_after": minutes(x, y, ["--disruption", str(disruption)]),
        }
        for x, y in ((a, b), (b, a))
    ]


def build_closures(version: str, *, datasets: bool = True) -> Path:
    """Everything of the objective, at the weekday baseline, into `closures/`."""
    date, depart = DAYS["weekday"], BASELINE_DEPART
    out = access_root() / version / "closures"
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    timetable = access_root() / version / "timetable" / date.isoformat()
    service = load_service(version, date)
    stations = _stations(version, date, depart)

    planned = [*CORRIDORS, *SERVICES]
    results = _run(planned, service, version, date, depart, tmp, tmp / "changes.parquet")
    logger.info("%d closures and cuts done", len(planned))

    swiss = stations.select("station_idx", "station_id")
    central = pl.read_parquet(
        graph_root() / version / "node_metrics.parquet", columns=["station_id", "betweenness"]
    ).join(swiss, on="station_id")
    changes = pl.read_parquet(tmp / "changes.parquet").join(swiss, on="station_idx")
    places, ranks = interchange_scenarios(changes, central, service.names)
    half = (len(places) + 1) // 2
    for part in (places[:half], places[half:]):
        results |= _run(part, service, version, date, depart, tmp)
    for place, rank in zip(places, ranks, strict=True):
        results[place.slug] |= rank
    logger.info("%d interchanges done", len(places))

    first = CORRIDORS[0]
    others = {}
    for label, day, at in MORE_TIMES:
        there = service if day == date else load_service(version, day)
        others[label] = _run([first], there, version, day, at, tmp / "times" / slugify(label))[
            first.slug
        ]
    assert first.between
    journeys = example_journeys(
        service, timetable, tmp / first.slug / "disruption.json", *first.between, depart
    )

    subprocess.run(
        [
            str(engine_binary()),
            "alternatives",
            str(timetable),
            "--out",
            str(tmp),
            "--depart",
            str(depart),
        ],
        check=True,
        capture_output=True,
    )
    single = alternatives(
        pl.read_parquet(tmp / "alternatives.parquet"), stations.drop("base"), service.names
    )
    single.write_parquet(tmp / "alternatives.parquet")

    table = stations.select("station_idx", pl.col("base").alias("all"))
    for scenario in planned:
        after = pl.read_parquet(
            tmp / scenario.slug / "origins.parquet", columns=["origin_idx", "r60_after"]
        )
        table = table.join(
            after.rename({"r60_after": scenario.slug}), left_on="station_idx", right_on="origin_idx"
        )
    table.sort("station_idx").write_parquet(tmp / "stations.parquet")
    summary = {
        "date": date.isoformat(),
        "depart_secs": depart,
        "share": SHARE,
        "scenarios": list(results.values()),
        "other_times": others,
        "example": journeys,
        "alternatives": summarise_alternatives(single),
    }
    (tmp / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    if datasets:
        for scenario in planned:
            closed = (scenario.slug, out / scenario.slug / "disruption.json")
            build_dataset(version, date, depart, closed=closed)
            logger.info("dataset of %s done", scenario.name)
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Corridor closures and other disruptions")
    parser.add_argument("--version", default=None, help="snapshot; default: the newest")
    parser.add_argument("--between", nargs=2, metavar=("A", "B"), help="close one corridor only")
    parser.add_argument(
        "--link", nargs=2, action="append", metavar=("A", "B"), help="close these rail links only"
    )
    parser.add_argument("--day", choices=list(DAYS), default="weekday", help="with one closure")
    parser.add_argument("--time", default="12:00", help="HH:MM, with one closure")
    parser.add_argument("--no-datasets", action="store_true", help="skip the maps of the page")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    version = args.version or sorted(p.name for p in access_root().iterdir() if p.is_dir())[-1]
    if not (args.between or args.link):
        print(build_closures(version, datasets=not args.no_datasets))
        return
    name = "–".join(args.between or args.link[0])
    links = tuple((a, b) for a, b in args.link or ())
    between = tuple(args.between) if args.between else None
    scenario = Scenario(slugify(name), "corridor", name, between, links)
    hours, minutes = (int(x) for x in args.time.split(":"))
    date, depart = DAYS[args.day], hours * 3600 + minutes * 60
    root = access_root() / version / "closures-own" / date.isoformat() / args.time.replace(":", "")
    found = _run([scenario], load_service(version, date), version, date, depart, root)
    print(json.dumps(found[scenario.slug], indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
