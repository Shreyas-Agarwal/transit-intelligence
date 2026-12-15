"""Zurich operational subset derivation (ADR 0011) — ported from
`domains/gtfs_s/scripts/transit_subset/subset_builder.py`, which stays in
place unchanged. Same trip/route universe derivation, same
internal/crossing classification; the only difference is where the tables
come from: already-loaded Bronze Parquet DataFrames instead of `pl.scan_csv`
against a fixed `GTFS_DIR`.

Unlike trips/routes, `stops` is a fact table — every bronze row is kept, and
classified on two independent dimensions (ADR 0016 section 5):

* `geographic_scope` — from coordinates only: `inside` the region's boundary
  (today a latitude/longitude box, `ZurichConfig`), `outside` it, or `unknown`
  when the stop has no usable location.
* `network_relation` — from trips only. A *regional trip* calls at an inside
  stop. `internal` is an inside stop such a trip calls at, `boundary` any other
  stop it calls at (Zurich trips continuing to Winterthur or Baden), `external`
  a stop no regional trip calls at.

Expanding from Zurich to all of Switzerland only changes what `inside` means;
`network_relation` follows from the same trip adjacency unchanged.

Kept lazy through the joins (`.lazy()` / `.collect(engine="streaming")` per step) per ADR 0011's
own processing guidance — predicate/projection pushdown and semi joins matter
here since `stop_times` is tens of millions of rows nationwide.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from .contract import apply_contract, typed
from .identity import StationAliases
from .ids import with_stable_key
from .modes import mode_family
from .service_calendar import build_service_days
from .source import source_id
from .stations import assign_stations, build_stations
from .tables import Tables, as_lazy

SCAN_CHUNK_ROWS = 5_000_000


@dataclass(frozen=True)
class ZurichConfig:
    """The region boundary: a lat/lon bounding box (WGS84).

    The default covers the City of Zürich, the airport (Kloten) and the inner
    agglomeration. A box is deliberately simple and dependency-free; it
    includes some neighbouring-municipality stops (Dübendorf, Wallisellen,
    Zollikon, ...) and cannot express the exact city limit. Swapping it for a
    polygon (or the canton) only means changing `build_internal_stop_ids` —
    `boundary` / `external` classification is derived from trip adjacency and
    is unaffected. See ADR 0015 for the open decision on the real boundary.
    """

    min_lat: float = 47.32
    max_lat: float = 47.46
    min_lon: float = 8.44
    max_lon: float = 8.63


class ZurichSubsetBuilder:
    def __init__(
        self,
        tables: Tables,
        config: ZurichConfig | None = None,
        aliases: StationAliases | None = None,
    ) -> None:
        self.aliases = aliases
        # Typed (ADR 0015) and lazy, so the ~50M-row `stop_times` is streamed
        # rather than held in memory.
        raw = as_lazy(tables)
        self.tables = apply_contract(raw)
        # Heavy filters run on the untyped table and only the (small) result is
        # typed: parsing times for all ~50M nationwide rows first costs >3 GB.
        self._raw_stop_times = raw.get("stop_times")
        self.config = config or ZurichConfig()

    def build_internal_stop_ids(self) -> pl.DataFrame:
        """`stop_id`s of stops that are `internal` to the region — the
        region's own membership test, today a coordinate bounding box."""
        c = self.config
        return (
            self.tables["stops"]
            .filter(
                pl.col("stop_lat").is_between(c.min_lat, c.max_lat)
                & pl.col("stop_lon").is_between(c.min_lon, c.max_lon)
            )
            .select("stop_id")
            .collect(engine="streaming")
        )

    def build_stops(
        self, inside_stop_ids: pl.DataFrame, served_stop_ids: pl.DataFrame
    ) -> pl.DataFrame:
        """Every bronze stop with `geographic_scope` and `network_relation`.
        `served_stop_ids` are the stops regional trips call at. No rows are
        dropped."""
        source = self.tables["stops"]
        if "location_state" not in source.collect_schema().names():
            source = source.with_columns(
                pl.when(pl.col("stop_lat").is_null() | pl.col("stop_lon").is_null())
                .then(pl.lit("missing"))
                .otherwise(pl.lit("ok"))
                .alias("location_state")
            )
        inside = pl.col("stop_id").is_in(inside_stop_ids["stop_id"].implode())
        served = pl.col("stop_id").is_in(served_stop_ids["stop_id"].implode())
        stops = source.with_columns(
            pl.when(inside)
            .then(pl.lit("inside"))
            .when(pl.col("location_state") == "ok")
            .then(pl.lit("outside"))
            .otherwise(pl.lit("unknown"))
            .alias("geographic_scope"),
            pl.when(served & inside)
            .then(pl.lit("internal"))
            .when(served)
            .then(pl.lit("boundary"))
            .otherwise(pl.lit("external"))
            .alias("network_relation"),
        ).collect(engine="streaming")
        return assign_stations(stops, self.aliases)

    def build_internal_stops(self, stops: pl.DataFrame) -> pl.DataFrame:
        """The inside-the-region slice of `stops` — the operational-scope
        subset (ADR 0011's original "Zurich stops") that `trip_ids`,
        `internal_trips`, etc. are actually derived from. Kept as its own
        artifact so consumers that want "just the region's stops" don't have
        to re-filter the fact table themselves."""
        return stops.filter(pl.col("geographic_scope") == "inside").drop(
            "geographic_scope", "network_relation"
        )

    def build_trip_ids(self, stop_ids: pl.DataFrame) -> pl.DataFrame:
        return (
            self.tables["stop_times"]
            .lazy()
            .join(stop_ids.lazy().select("stop_id"), on="stop_id", how="semi")
            .select("trip_id")
            .unique()
            .collect(engine="streaming")
        )

    def build_trips(self, trip_ids: pl.DataFrame) -> pl.DataFrame:
        return (
            self.tables["trips"]
            .lazy()
            .join(trip_ids.lazy(), on="trip_id", how="semi")
            .collect(engine="streaming")
        )

    def build_routes(self, trips: pl.DataFrame) -> pl.DataFrame:
        source = self.tables["routes"]
        has_type = "route_type" in source.collect_schema().names()
        routes = (
            source.join(trips.lazy().select("route_id").unique(), on="route_id", how="semi")
            .with_columns(
                mode_family(pl.col("route_type") if has_type else pl.lit(None)).alias("mode")
            )
            .collect(engine="streaming")
        )
        # A "line" outlives a timetable year: route_ids embed the year
        # (`...-j26-1` -> `...-j27-1`), but agency + public name + type don't.
        line_cols = [
            c for c in ("agency_id", "route_short_name", "route_type") if c in routes.columns
        ]
        return (
            with_stable_key(routes, "line_key", "line", line_cols, source_id())
            if line_cols
            else routes
        )

    def build_classified_trips(
        self, internal_stop_ids: pl.DataFrame, zurich_trips: pl.DataFrame
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        stop_times = self.tables["stop_times"].lazy()

        relevant_stop_times = stop_times.join(
            zurich_trips.lazy().select("trip_id"), on="trip_id", how="semi"
        )

        trip_stop_counts = relevant_stop_times.group_by("trip_id").agg(
            pl.len().alias("total_stops")
        )

        zurich_stop_counts = (
            relevant_stop_times.join(
                internal_stop_ids.lazy().select("stop_id"), on="stop_id", how="semi"
            )
            .group_by("trip_id")
            .agg(pl.len().alias("zurich_stops"))
        )

        trip_classification = trip_stop_counts.join(
            zurich_stop_counts, on="trip_id", how="inner"
        ).with_columns(
            pl.when(pl.col("total_stops") == pl.col("zurich_stops"))
            .then(pl.lit("internal"))
            .otherwise(pl.lit("crossing"))
            .alias("trip_type")
        )

        classified_trips = (
            zurich_trips.lazy()
            .join(trip_classification, on="trip_id", how="inner")
            .collect(engine="streaming")
        )

        internal_trips = classified_trips.filter(pl.col("trip_type") == "internal").drop(
            "trip_type", "total_stops", "zurich_stops"
        )
        crossing_trips = classified_trips.filter(pl.col("trip_type") == "crossing").drop(
            "trip_type", "total_stops", "zurich_stops"
        )

        return internal_trips, crossing_trips

    def build_classified_routes(
        self,
        zurich_routes: pl.DataFrame,
        internal_trips: pl.DataFrame,
        crossing_trips: pl.DataFrame,
    ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        internal = internal_trips.lazy().with_columns(pl.lit("internal").alias("trip_type"))
        crossing = crossing_trips.lazy().with_columns(pl.lit("crossing").alias("trip_type"))

        classified_trips = pl.concat([internal, crossing])

        route_classification = (
            classified_trips.group_by("route_id")
            .agg(pl.col("trip_type").unique())
            .with_columns(
                pl.when(pl.col("trip_type").list.len() == 1)
                .then(pl.col("trip_type").list.first())
                .otherwise(pl.lit("mixed"))
                .alias("classification")
            )
        )

        classified_routes = (
            zurich_routes.lazy()
            .join(route_classification, on="route_id", how="inner")
            .collect(engine="streaming")
        )

        internal_routes = classified_routes.filter(pl.col("classification") == "internal").drop(
            "classification", "trip_type"
        )
        crossing_routes = classified_routes.filter(pl.col("classification") == "crossing").drop(
            "classification", "trip_type"
        )
        mixed_routes = classified_routes.filter(pl.col("classification") == "mixed").drop(
            "classification", "trip_type"
        )

        return internal_routes, crossing_routes, mixed_routes

    def build_stop_times(
        self, trip_ids: pl.DataFrame, source: pl.DataFrame | None = None
    ) -> pl.DataFrame:
        """`stop_times` rows of `trip_ids`. Pass `source` (an already-derived
        `stop_times` subset) to filter that instead of rescanning the full
        nationwide table."""
        wanted = trip_ids.lazy().select("trip_id").unique()
        if source is not None:
            return source.lazy().join(wanted, on="trip_id", how="semi").collect(engine="streaming")
        assert self._raw_stop_times is not None
        # Scan in slices and keep only the wanted rows of each: one 50M-row
        # semi-join materialises far more than the ~4M rows it returns.
        total = self._raw_stop_times.select(pl.len()).collect().item()
        parts = [
            self._raw_stop_times.slice(offset, SCAN_CHUNK_ROWS)
            .join(wanted, on="trip_id", how="semi")
            .collect(engine="streaming")
            for offset in range(0, total, SCAN_CHUNK_ROWS)
        ]
        rows = pl.concat(parts) if parts else self._raw_stop_times.head(0).collect()
        return typed("stop_times", rows.lazy()).collect()

    def build_service_days(self, trips: pl.DataFrame) -> pl.DataFrame | None:
        if "service_id" not in trips.columns:
            return None
        return build_service_days(
            self.tables.get("calendar"),
            self.tables.get("calendar_dates"),
            trips.select("service_id").unique(),
        )

    def build_calendar(self, trips: pl.DataFrame) -> pl.DataFrame | None:
        if "calendar" not in self.tables:
            return None
        return (
            self.tables["calendar"]
            .lazy()
            .join(trips.lazy().select("service_id").unique(), on="service_id", how="semi")
            .collect(engine="streaming")
        )

    def build_calendar_dates(self, trips: pl.DataFrame) -> pl.DataFrame | None:
        if "calendar_dates" not in self.tables:
            return None
        return (
            self.tables["calendar_dates"]
            .lazy()
            .join(trips.lazy().select("service_id").unique(), on="service_id", how="semi")
            .collect(engine="streaming")
        )

    def build_agencies(self, routes: pl.DataFrame) -> pl.DataFrame | None:
        if "agency" not in self.tables:
            return None
        return (
            self.tables["agency"]
            .lazy()
            .join(routes.lazy().select("agency_id").unique(), on="agency_id", how="semi")
            .collect(engine="streaming")
        )

    def build_frequencies(self, trips: pl.DataFrame) -> pl.DataFrame | None:
        if "frequencies" not in self.tables:
            return None
        return (
            self.tables["frequencies"]
            .lazy()
            .join(trips.lazy().select("trip_id").unique(), on="trip_id", how="semi")
            .collect(engine="streaming")
        )


@dataclass
class ZurichSubset:
    """Every artifact ADR 0011 defines, named flat (matching the Bronze
    snapshot's own flat `stops.parquet` / `trips.parquet` / ... convention) —
    `None` for an optional artifact whose source table wasn't present in
    this snapshot.

    `stops` is the one exception to "subset": it's every bronze stop, tagged
    with `geographic_scope` and `network_relation`, not filtered down.
    `internal_stops` is the actual operational-scope subset — what `trips`,
    `routes`, `stop_times`, etc. are all derived from — kept as its own
    artifact rather than folded into `stops`.
    """

    stops: pl.DataFrame
    stations: pl.DataFrame
    internal_stops: pl.DataFrame
    trip_ids: pl.DataFrame
    trips: pl.DataFrame
    internal_trips: pl.DataFrame
    crossing_trips: pl.DataFrame
    routes: pl.DataFrame
    internal_routes: pl.DataFrame
    crossing_routes: pl.DataFrame
    mixed_routes: pl.DataFrame
    stop_times: pl.DataFrame
    internal_stop_times: pl.DataFrame
    crossing_stop_times: pl.DataFrame
    calendar: pl.DataFrame | None
    calendar_dates: pl.DataFrame | None
    agencies: pl.DataFrame | None
    frequencies: pl.DataFrame | None
    # `(service_id, date)` for every date a Zurich-touching service runs
    # (calendar + calendar_dates exceptions expanded; `service_calendar.py`).
    service_days: pl.DataFrame | None

    def artifacts(self) -> dict[str, pl.DataFrame]:
        """Name -> DataFrame for every artifact actually produced (skips the
        `None` optional ones)."""
        return {name: df for name, df in vars(self).items() if df is not None}


def build_zurich_subset(
    tables: Tables,
    config: ZurichConfig | None = None,
    aliases: StationAliases | None = None,
) -> ZurichSubset:
    builder = ZurichSubsetBuilder(tables, config, aliases)

    internal_stop_ids = builder.build_internal_stop_ids()
    trip_ids = builder.build_trip_ids(internal_stop_ids)
    trips = builder.build_trips(trip_ids)
    routes = builder.build_routes(trips)

    internal_trips, crossing_trips = builder.build_classified_trips(internal_stop_ids, trips)
    internal_routes, crossing_routes, mixed_routes = builder.build_classified_routes(
        routes, internal_trips, crossing_trips
    )

    stop_times = builder.build_stop_times(trip_ids)
    stops = builder.build_stops(internal_stop_ids, stop_times.select("stop_id").unique())
    internal_stops = builder.build_internal_stops(stops)
    # Derived from the already-subset `stop_times`, not the nationwide table.
    internal_stop_times = builder.build_stop_times(internal_trips, source=stop_times)
    crossing_stop_times = builder.build_stop_times(crossing_trips, source=stop_times)

    return ZurichSubset(
        stops=stops,
        stations=build_stations(stops),
        internal_stops=internal_stops,
        trip_ids=trip_ids,
        trips=trips,
        internal_trips=internal_trips,
        crossing_trips=crossing_trips,
        routes=routes,
        internal_routes=internal_routes,
        crossing_routes=crossing_routes,
        mixed_routes=mixed_routes,
        stop_times=stop_times,
        internal_stop_times=internal_stop_times,
        crossing_stop_times=crossing_stop_times,
        calendar=builder.build_calendar(trips),
        calendar_dates=builder.build_calendar_dates(trips),
        agencies=builder.build_agencies(routes),
        frequencies=builder.build_frequencies(trips),
        service_days=builder.build_service_days(trips),
    )
