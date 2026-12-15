"""A city as a view over the national network (Sprint 07, Objective 4).

`python -m ingestion.transform.city_view CITY [--version V] [--rebuild]`

Silver has no region. A city is its list entry (`cities.toml`) applied to one snapshot:

* **inside** stations are those whose position is within the boundary. A trip is the city's when
  it calls at a stop (platform) inside it;
* **boundary** stations are the others that a trip calling inside also calls at (Zürich trips
  continuing to Winterthur or Baden), read from the trips' stop events, broken trips included;
* **edges** are the national edges between those stations, whichever trips make them: the same rule
  as the Zurich graph of contract 3, where a hop was dropped only if it touched a station no trip
  of the city calls at. The weights are the national ones for those edges;
* **trips per day** counts the trips with such a pattern, per weekday, through the service calendar;
* **hubs** are the 50 busiest inside stations, and the suitability uses (ADR 0016 section 7) are
  judged on the city's own trips and stations, not the country's;
* **node_metrics** has exact betweenness for the view, and the busiest corridors.

The result is cached under `data/silver/<source_id>/city/<city>/<version>/`, written to a staging
directory first and moved into place like every other Silver output.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .analytics import compute_analytics
from .city import City, CityError, get_city
from .contract import CONTRACT_VERSION
from .diagnostics import diagnostics_root
from .graph import TransitGraph
from .partitions import read_buckets
from .reliability import Check, Severity
from .runlog import memory_note
from .service_calendar import weekday_date_counts
from .silver_paths import SilverLayout, city_root, graph_root, silver_root
from .source import source_id
from .suitability import HUB_COUNT, FactsCollector, NetworkFacts, assess

logger = logging.getLogger(__name__)

# Betweenness is exact up to this many stations; a city's view is far below it.
CITY_EXACT_MAX_NODES = 6000
VIEW_FILE = "view.json"
FRAMES = (
    "nodes",
    "edges",
    "edge_geometry",
    "edge_weights",
    "transfer_edges",
    "node_metrics",
    "busiest_corridors",
    "hubs",
    "trips_per_day",
)


class CityViewError(RuntimeError):
    """The snapshot is missing or its contract is not the one this code reads."""


@dataclass
class CityView:
    city: City
    version: str
    nodes: pl.DataFrame  # the graph's node columns, plus `relation`: inside | boundary
    edges: pl.DataFrame
    edge_geometry: pl.DataFrame
    edge_weights: pl.DataFrame
    transfer_edges: pl.DataFrame
    node_metrics: pl.DataFrame
    busiest_corridors: pl.DataFrame
    hubs: pl.DataFrame
    trips_per_day: pl.DataFrame  # `dow` (1 = Monday), `trips_per_day`, averaged over that weekday
    suitability: dict[str, dict[str, object]]
    diagnostics: dict[str, int]

    def frames(self) -> dict[str, pl.DataFrame]:
        return {name: getattr(self, name) for name in FRAMES}

    def inside_ids(self) -> frozenset[str]:
        return frozenset(self.nodes.filter(pl.col("relation") == "inside")["station_id"])


def _scan(directory: Path, name: str) -> pl.LazyFrame:
    return pl.scan_parquet(directory / f"{name}.parquet")


def _regional_pattern_keys(static: Path, inside_stops: pl.Series) -> pl.DataFrame:
    """The journey patterns that call at an inside stop."""
    return (
        _scan(static, "pattern_stops")
        .filter(pl.col("stop_id").is_in(inside_stops.implode()))
        .select("pattern_key")
        .unique()
        .collect(engine="streaming")
    )


def _regional_trips_per_day(
    static: Path, patterns: pl.DataFrame, trips: pl.DataFrame
) -> pl.DataFrame:
    """Average trips on each weekday of the regional patterns, through the service calendar."""
    counts = (
        pl.scan_parquet(static / "trip_times" / "bucket=*.parquet")
        .join(patterns.lazy(), on="pattern_key", how="semi")
        .select("trip_id")
        .join(trips.lazy().select("trip_id", "service_id"), on="trip_id")
        .group_by("service_id")
        .agg(pl.len().alias("trips"))
        .collect(engine="streaming")
    )
    per_service, per_weekday = weekday_date_counts(
        pl.scan_parquet(static / "service_days" / "part=*.parquet")
    )
    weighted = (
        counts.join(per_service, on="service_id")
        .group_by("dow")
        .agg((pl.col("trips") * pl.col("n_dates")).sum().alias("weighted"))
    )
    # A weekday no service runs on has no row in `per_weekday`; it has no trips.
    return (
        pl.DataFrame({"dow": pl.Series(range(1, 8), dtype=pl.Int8)})
        .join(per_weekday, on="dow", how="left")
        .join(weighted, on="dow", how="left")
        .select(
            "dow",
            (pl.col("weighted").fill_null(0) / pl.col("n_total").fill_null(1)).alias(
                "trips_per_day"
            ),
        )
        .sort("dow")
    )


def _city_scan(
    static: Path, stops: pl.DataFrame, trips: pl.DataFrame, inside_stops: pl.Series
) -> tuple[NetworkFacts, int, pl.Series]:
    """One pass over `stop_times` for the trips that call at an inside stop: the suitability facts
    over their events, how many there are, and the stations they call at."""
    broken = trips.filter(pl.col("sequence_state") == "broken").select("trip_id")
    collector = FactsCollector(stops, broken)
    regional: list[pl.DataFrame] = []
    called: list[pl.DataFrame] = []
    for rows in read_buckets(static):
        ids = (
            rows.filter(pl.col("stop_id").is_in(inside_stops.implode())).select("trip_id").unique()
        )
        regional.append(ids)
        kept = rows.join(ids, on="trip_id", how="semi")
        collector.add(kept)
        called.append(kept.select("stop_id").unique())
    trip_ids = pl.concat(regional)
    collector.set_trips(
        trips.join(trip_ids, on="trip_id", how="semi").select("sequence_state", "calendar_state")
    )
    stations = (
        pl.concat(called).unique().join(stops.select("stop_id", "station_id"), on="stop_id")
    )["station_id"].unique()
    return collector.finish(stops), trip_ids.height, stations


def _national_checks(version: str) -> list[Check]:
    path = diagnostics_root() / version / "checks.parquet"
    if not path.exists():
        return []
    return [
        Check(
            row["table"],
            row["field"],
            row["defect"],
            row["disposition"],
            row["affected_count"],
            row["total_count"],
            Severity(row["severity"]),
        )
        for row in pl.read_parquet(path).iter_rows(named=True)
    ]


def _hubs(nodes: pl.DataFrame, metrics: pl.DataFrame) -> pl.DataFrame:
    if metrics.height == 0:
        return pl.DataFrame(
            schema={
                "rank": pl.UInt32,
                "station_id": pl.String,
                "station_key": pl.Int64,
                "station_name": pl.String,
                "strength": pl.Float64,
            }
        )
    return (
        metrics.join(
            nodes.filter(pl.col("relation") == "inside").select("station_id", "station_name"),
            on="station_id",
        )
        .with_columns((pl.col("strength_in") + pl.col("strength_out")).alias("strength"))
        .sort(["strength", "station_id"], descending=[True, False])
        .head(HUB_COUNT)
        .with_row_index("rank", offset=1)
        .select("rank", "station_id", "station_key", "station_name", "strength")
    )


def build_city_view(city: City, version: str | None = None) -> CityView:
    if city.source != source_id():
        raise CityError(f"city {city.id!r} reads {city.source!r}, this run reads {source_id()!r}")
    graph_layout = SilverLayout(graph_root())
    version = version or graph_layout.current_latest_version()
    if version is None:
        raise CityViewError("no graph snapshot yet; run the transform first")
    national = graph_layout.final_dir(version)
    static = SilverLayout(silver_root()).final_dir(version)
    if not (national / "contract.json").exists() or not (static / "contract.json").exists():
        raise CityViewError(f"no snapshot {version}")
    contract = json.loads((national / "contract.json").read_text())
    if contract["contract_version"] != CONTRACT_VERSION:
        raise CityViewError(
            f"{version} has contract version {contract['contract_version']}, "
            f"need {CONTRACT_VERSION}; transform it again"
        )

    stations = _scan(static, "stations").select("station_id", "station_lat", "station_lon")
    inside = (
        stations.filter(city.boundary.contains("station_lat", "station_lon"))
        .select("station_id")
        .collect()["station_id"]
    )
    trips = (
        pl.scan_parquet(static / "trips.parquet")
        .select("trip_id", "service_id", "sequence_state", "calendar_state")
        .collect()
    )
    all_stops = (
        _scan(static, "stops")
        .select("stop_id", "station_id", "location_state", "stop_lat", "stop_lon")
        .collect()
    )
    # A trip is the city's when it calls at a stop (a platform) inside the boundary.
    inside_stops = all_stops.filter(city.boundary.contains("stop_lat", "stop_lon"))["stop_id"]
    facts, regional_trips, reached = _city_scan(static, all_stops, trips, inside_stops)
    pattern_keys = _regional_pattern_keys(static, inside_stops)
    logger.info(
        "city %s: %d inside stations, %d regional trips%s",
        city.id,
        inside.len(),
        regional_trips,
        memory_note(),
    )

    inside_set = set(inside)
    members = pl.concat([inside, reached]).unique()
    nodes = (
        _scan(national, "nodes")
        .filter(pl.col("station_id").is_in(members.implode()))
        .with_columns(
            pl.when(pl.col("station_id").is_in(inside.implode()))
            .then(pl.lit("inside"))
            .otherwise(pl.lit("boundary"))
            .alias("relation")
        )
        .collect()
    )
    ids = nodes["station_id"]
    edges = (
        _scan(national, "edges")
        .filter(
            pl.col("source_station_id").is_in(ids.implode())
            & pl.col("target_station_id").is_in(ids.implode())
        )
        .collect()
    )
    keys = edges["edge_key"]
    edge_weights = (
        _scan(national, "edge_weights").filter(pl.col("edge_key").is_in(keys.implode())).collect()
    )
    edge_geometry = (
        _scan(national, "edge_geometry").filter(pl.col("edge_key").is_in(keys.implode())).collect()
    )
    transfers = (
        _scan(national, "transfer_edges")
        .filter(
            pl.col("source_station_id").is_in(ids.implode())
            & pl.col("target_station_id").is_in(ids.implode())
        )
        .collect()
    )
    node_metrics, corridors, info = compute_analytics(
        nodes, edges, transfers, exact_max_nodes=CITY_EXACT_MAX_NODES
    )
    hubs = _hubs(nodes, node_metrics)
    logger.info("city %s: %d nodes, %d edges%s", city.id, nodes.height, edges.height, memory_note())

    trips_per_day = _regional_trips_per_day(static, pattern_keys, trips)
    graph = TransitGraph(
        nodes=nodes.drop("relation"),
        edges=edges,
        edge_geometry=edge_geometry,
        edge_weights=edge_weights,
        transfer_edges=transfers,
        node_metrics=node_metrics,
        busiest_corridors=corridors,
    )
    suitability = assess(_national_checks(version), facts, graph, within=frozenset(inside_set))
    logger.info("city %s: suitability done%s", city.id, memory_note())

    return CityView(
        city=city,
        version=version,
        nodes=nodes,
        edges=edges,
        edge_geometry=edge_geometry,
        edge_weights=edge_weights,
        transfer_edges=transfers,
        node_metrics=node_metrics,
        busiest_corridors=corridors,
        hubs=hubs,
        trips_per_day=trips_per_day,
        suitability=suitability,
        diagnostics={
            "inside_stations": inside.len(),
            "boundary_stations": nodes.height
            - len([s for s in nodes["station_id"] if s in inside_set]),
            "regional_patterns": pattern_keys.height,
            "regional_trips": regional_trips,
            **info,
        },
    )


def write_city_view(view: CityView) -> Path:
    """Writes the view into staging and moves it into place; `latest` only moves forward."""
    layout = SilverLayout(city_root(view.city.id))
    staging = layout.staging_dir(view.version)
    if staging.exists():
        for old in staging.iterdir():
            old.unlink()
    staging.mkdir(parents=True, exist_ok=True)
    for name, frame in view.frames().items():
        frame.write_parquet(staging / f"{name}.parquet")
    meta = {
        "contract_version": CONTRACT_VERSION,
        "source_id": source_id(),
        "snapshot_version": view.version,
        "city": {
            "id": view.city.id,
            "name": view.city.name,
            "country": view.city.country,
            "boundary": view.city.boundary.describe(),
        },
        "row_counts": {name: frame.height for name, frame in view.frames().items()},
        "diagnostics": view.diagnostics,
        "suitability": view.suitability,
    }
    (staging / VIEW_FILE).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    final = layout.publish(staging, view.version)
    layout.advance_latest_if_newer(view.version)
    return final


def read_city_view(city: City, version: str) -> CityView | None:
    """The cached view of `version`, or `None` if it is missing or of another contract."""
    directory = SilverLayout(city_root(city.id)).final_dir(version)
    meta_file = directory / VIEW_FILE
    if not meta_file.exists():
        return None
    meta = json.loads(meta_file.read_text())
    if meta["contract_version"] != CONTRACT_VERSION:
        return None
    if meta["city"]["boundary"] != city.boundary.describe():
        return None  # the boundary changed since this view was built
    frames = {name: pl.read_parquet(directory / f"{name}.parquet") for name in FRAMES}
    return CityView(
        city=city,
        version=version,
        suitability=meta["suitability"],
        diagnostics=meta["diagnostics"],
        **frames,
    )


def city_view(city: City, version: str | None = None, rebuild: bool = False) -> CityView:
    """The view of `city` on `version` (default: the latest graph snapshot), from the cache
    when it is there."""
    version = version or SilverLayout(graph_root()).current_latest_version()
    if version is None:
        raise CityViewError("no graph snapshot yet; run the transform first")
    if not rebuild and (cached := read_city_view(city, version)) is not None:
        return cached
    view = build_city_view(city, version)
    write_city_view(view)
    return view


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.city_view")
    parser.add_argument("city", help="a city id from cities.toml")
    parser.add_argument("--version", help="snapshot to read (default: latest)")
    parser.add_argument("--rebuild", action="store_true", help="ignore the cached view")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        view = city_view(get_city(args.city), args.version, args.rebuild)
    except (CityError, CityViewError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"{view.city.name} on {view.version}")
    for key, value in view.diagnostics.items():
        print(f"  {key}: {value}")
    for use, verdict in view.suitability.items():
        print(f"  {use}: {verdict['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
