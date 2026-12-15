"""Timetable comparison: how much did the zone's static timetable change
between two snapshots? (`python -m ingestion.transform.compare OLD NEW`)

Both snapshots must already have been transformed under the *same* contract and
boundary (`python -m ingestion.transform --version V`), so differences reflect
the timetable, not the method. Everything is restricted to the zone: stations
and edges are the network's non-`external` ones, trips are those touching the
region (the Silver `trips` artifact).

Five levels, each answering a different question:

* **stations** — added / removed / renamed / moved (> `MOVED_METRES`);
* **lines** — added / removed, by `line_key` (stable across timetable years,
  unlike `route_id`);
* **edges** — added / removed station-to-station links per mode, and for links in
  both, whether service got more or less frequent;
* **trips** — for trips present (by `trip_id`) in both: unchanged, *retimed*
  (same stops, different times), *platform_changed* (same stations, different
  platforms) or *rerouted* (different stations); plus added and removed;
* **daily service** — zone trips running per date over the dates both timetables
  cover, so a change in *when* service runs shows up even when no trip is new.

Caveat on `trip_id` matching: a trip that newly starts or stops touching the
zone appears as added/removed even though it exists in both feeds.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from .geometry import haversine_m
from .silver_paths import SilverLayout, compare_root, graph_root

MOVED_METRES = 50.0
# An edge's frequency counts as changed past BOTH of these.
FREQUENCY_REL_TOLERANCE = 0.05
FREQUENCY_ABS_TOLERANCE = 0.5  # trips per day


@dataclass
class Comparison:
    old: str
    new: str
    summary: dict[str, object]
    tables: dict[str, pl.DataFrame]


def _read(directory: Path, name: str) -> pl.DataFrame:
    if name == "stop_times":
        # Partitioned in buckets. Joined whole, so only fit for a small feed until the comparer
        # works through a city view (Sprint 07, Objective 5).
        return pl.read_parquet(directory / "stop_times" / "bucket=*.parquet")
    if name == "service_days":
        return pl.read_parquet(directory / "service_days" / "part=*.parquet")
    return pl.read_parquet(directory / f"{name}.parquet")


def _stations(old: pl.DataFrame, new: pl.DataFrame) -> tuple[pl.DataFrame, dict[str, int]]:
    joined = old.join(new, on="station_id", how="full", suffix="_new", coalesce=True)
    moved = haversine_m(
        pl.col("station_lat"),
        pl.col("station_lon"),
        pl.col("station_lat_new"),
        pl.col("station_lon_new"),
    )
    status = (
        pl.when(pl.col("station_name").is_null())
        .then(pl.lit("added"))
        .when(pl.col("station_name_new").is_null())
        .then(pl.lit("removed"))
        .when(pl.col("station_name") != pl.col("station_name_new"))
        .then(pl.lit("renamed"))
        .when(moved > MOVED_METRES)
        .then(pl.lit("moved"))
        .otherwise(pl.lit("unchanged"))
    )
    out = joined.with_columns(status.alias("status")).select(
        "station_id",
        pl.coalesce("station_name_new", "station_name").alias("station_name"),
        pl.col("station_name").alias("old_name"),
        pl.col("station_name_new").alias("new_name"),
        moved.alias("moved_m"),
        "status",
    )
    return out, _counts(out["status"])


def _counts(series: pl.Series) -> dict[str, int]:
    return {str(k): int(v) for k, v in series.value_counts().iter_rows()}


def _lines(old: pl.DataFrame, new: pl.DataFrame) -> tuple[pl.DataFrame, dict[str, int]]:
    def lines(routes: pl.DataFrame) -> pl.DataFrame:
        return routes.group_by("line_key").agg(
            pl.col("route_short_name").first().alias("line"),
            pl.col("mode").first(),
            pl.col("agency_id").first(),
            pl.len().alias("routes"),
        )

    out = (
        lines(old)
        .join(lines(new), on="line_key", how="full", suffix="_new", coalesce=True)
        .with_columns(
            pl.when(pl.col("line").is_null())
            .then(pl.lit("added"))
            .when(pl.col("line_new").is_null())
            .then(pl.lit("removed"))
            .otherwise(pl.lit("both"))
            .alias("status")
        )
        .select(
            "line_key",
            pl.coalesce("line_new", "line").alias("line"),
            pl.coalesce("mode_new", "mode").alias("mode"),
            pl.coalesce("agency_id_new", "agency_id").alias("agency_id"),
            pl.col("routes").alias("old_routes"),
            pl.col("routes_new").alias("new_routes"),
            "status",
        )
    )
    return out, _counts(out["status"])


def _edges(
    old: pl.DataFrame, new: pl.DataFrame, names: pl.DataFrame
) -> tuple[pl.DataFrame, dict[str, int]]:
    cols = ["edge_key", "source_station_id", "target_station_id", "mode", "avg_daily_trips"]
    joined = old.select(cols).join(
        new.select(cols), on="edge_key", how="full", suffix="_new", coalesce=True
    )
    delta = pl.col("avg_daily_trips_new").fill_null(0.0) - pl.col("avg_daily_trips").fill_null(0.0)
    base = pl.col("avg_daily_trips").fill_null(0.0)
    changed = (delta.abs() > FREQUENCY_ABS_TOLERANCE) & (
        delta.abs() > FREQUENCY_REL_TOLERANCE * base
    )
    status = (
        pl.when(pl.col("source_station_id").is_null())
        .then(pl.lit("added"))
        .when(pl.col("source_station_id_new").is_null())
        .then(pl.lit("removed"))
        .when(changed & (delta > 0))
        .then(pl.lit("more_frequent"))
        .when(changed)
        .then(pl.lit("less_frequent"))
        .otherwise(pl.lit("unchanged"))
    )
    out = (
        joined.with_columns(
            pl.coalesce("source_station_id_new", "source_station_id").alias("source_station_id"),
            pl.coalesce("target_station_id_new", "target_station_id").alias("target_station_id"),
            pl.coalesce("mode_new", "mode").alias("mode"),
        )
        .with_columns(status.alias("status"), delta.alias("delta_trips_per_day"))
        .join(
            names.rename({"station_id": "source_station_id", "station_name": "source_name"}),
            on="source_station_id",
            how="left",
        )
        .join(
            names.rename({"station_id": "target_station_id", "station_name": "target_name"}),
            on="target_station_id",
            how="left",
        )
        .select(
            "edge_key",
            "source_station_id",
            "target_station_id",
            "source_name",
            "target_name",
            "mode",
            pl.col("avg_daily_trips").alias("old_trips_per_day"),
            pl.col("avg_daily_trips_new").alias("new_trips_per_day"),
            "delta_trips_per_day",
            "status",
        )
        .sort("delta_trips_per_day", descending=True)
    )
    return out, _counts(out["status"])


def _trip_signatures(stop_times: pl.DataFrame, stops: pl.DataFrame) -> pl.DataFrame:
    """One row per trip: its pattern of stations, of platforms (stop ids) and of
    departure times, each as a string. Platform ids are reassigned between feeds
    far more often than the stations a trip serves change, so the two are kept
    apart."""
    return (
        stop_times.join(stops.select("stop_id", "station_id"), on="stop_id", how="left")
        .sort("trip_id", "stop_sequence")
        .group_by("trip_id", maintain_order=True)
        .agg(
            pl.col("station_id").fill_null("?").str.join("|").alias("stations"),
            pl.col("stop_id").str.join("|").alias("platforms"),
            pl.col("departure_secs").cast(pl.String).fill_null("").str.join("|").alias("times"),
        )
    )


def _trips(
    old: pl.DataFrame, old_stops: pl.DataFrame, new: pl.DataFrame, new_stops: pl.DataFrame
) -> tuple[pl.DataFrame, dict[str, int]]:
    """`rerouted` = serves different stations; `platform_changed` = same stations,
    different platforms; `retimed` = same stops, different departure times."""
    out = (
        _trip_signatures(old, old_stops)
        .join(
            _trip_signatures(new, new_stops),
            on="trip_id",
            how="full",
            suffix="_new",
            coalesce=True,
        )
        .with_columns(
            pl.when(pl.col("stations").is_null())
            .then(pl.lit("added"))
            .when(pl.col("stations_new").is_null())
            .then(pl.lit("removed"))
            .when(pl.col("stations") != pl.col("stations_new"))
            .then(pl.lit("rerouted"))
            .when(pl.col("platforms") != pl.col("platforms_new"))
            .then(pl.lit("platform_changed"))
            .when(pl.col("times") != pl.col("times_new"))
            .then(pl.lit("retimed"))
            .otherwise(pl.lit("unchanged"))
            .alias("status")
        )
        .select("trip_id", "status")
    )
    return out, _counts(out["status"])


def _daily_trips(trips: pl.DataFrame, service_days: pl.DataFrame) -> pl.DataFrame:
    per_service = trips.group_by("service_id").agg(pl.len().alias("trips"))
    return (
        service_days.join(per_service, on="service_id")
        .group_by("date")
        .agg(pl.col("trips").sum())
        .sort("date")
    )


def _daily(
    old_trips: pl.DataFrame,
    old_days: pl.DataFrame,
    new_trips: pl.DataFrame,
    new_days: pl.DataFrame,
) -> tuple[pl.DataFrame, dict[str, object]]:
    both = _daily_trips(old_trips, old_days).join(
        _daily_trips(new_trips, new_days), on="date", how="inner", suffix="_new"
    )
    out = both.rename({"trips": "old_trips", "trips_new": "new_trips"}).with_columns(
        (pl.col("new_trips") - pl.col("old_trips")).alias("delta"),
        pl.col("date").dt.weekday().cast(pl.Int8).alias("dow"),
    )
    summary: dict[str, object] = {"overlap_dates": out.height}
    if out.height:
        summary |= {
            "dates_with_different_service": int((out["delta"] != 0).sum()),
            "mean_old_trips_per_day": float(out["old_trips"].mean() or 0),  # pyright: ignore[reportArgumentType]
            "mean_new_trips_per_day": float(out["new_trips"].mean() or 0),  # pyright: ignore[reportArgumentType]
            "overlap_from": str(out["date"].min()),
            "overlap_to": str(out["date"].max()),
        }
    return out, summary


def compare_snapshots(old: str, new: str) -> Comparison:
    layout = SilverLayout()
    graph_layout = SilverLayout(graph_root())
    o_static, n_static = layout.final_dir(old), layout.final_dir(new)
    o_graph, n_graph = graph_layout.final_dir(old), graph_layout.final_dir(new)
    for directory in (o_static, n_static, o_graph, n_graph):
        if not directory.is_dir():
            raise FileNotFoundError(
                f"{directory} not found — transform that snapshot first: "
                "python -m ingestion.transform --version <version>"
            )

    contracts = {
        json.loads((d / "contract.json").read_text())["contract_version"]
        for d in (o_static, n_static, o_graph, n_graph)
    }
    if len(contracts) > 1:
        raise ValueError(
            f"snapshots were transformed under contract versions {sorted(contracts)}; "
            "derived keys differ between them, so transform both again"
        )

    o_nodes, n_nodes = _read(o_graph, "nodes"), _read(n_graph, "nodes")
    o_edges, n_edges = _read(o_graph, "edges"), _read(n_graph, "edges")
    names = pl.concat([o_nodes, n_nodes]).select("station_id", "station_name").unique("station_id")

    stations, station_counts = _stations(o_nodes, n_nodes)
    lines, line_counts = _lines(_read(o_static, "routes"), _read(n_static, "routes"))
    edges, edge_counts = _edges(o_edges, n_edges, names)
    trips, trip_counts = _trips(
        _read(o_static, "stop_times"),
        _read(o_static, "stops"),
        _read(n_static, "stop_times"),
        _read(n_static, "stops"),
    )
    daily, daily_summary = _daily(
        _read(o_static, "trips"),
        _read(o_static, "service_days"),
        _read(n_static, "trips"),
        _read(n_static, "service_days"),
    )

    def total(df: pl.DataFrame) -> float:
        return float(df["avg_daily_trips"].sum() or 0)

    summary: dict[str, object] = {
        "old": old,
        "new": new,
        "network": {
            "stations": [o_nodes.height, n_nodes.height],
            "edges": [o_edges.height, n_edges.height],
            "avg_daily_edge_trips": [total(o_edges), total(n_edges)],
        },
        "stations": station_counts,
        "lines": line_counts,
        "edges": edge_counts,
        "trips": trip_counts,
        "daily_service": daily_summary,
    }
    return Comparison(
        old=old,
        new=new,
        summary=summary,
        tables={
            "station_changes": stations.filter(pl.col("status") != "unchanged"),
            "line_changes": lines.filter(pl.col("status") != "both"),
            "edge_changes": edges.filter(pl.col("status") != "unchanged"),
            "trip_changes": trips.filter(pl.col("status") != "unchanged"),
            "daily_service": daily,
        },
    )


def _pct(part: int, whole: int) -> str:
    return f"{part / whole:.1%}" if whole else "n/a"


def render_markdown(c: Comparison) -> str:
    s = c.summary
    net = s["network"]
    assert isinstance(net, dict)
    trips: dict[str, int] = s["trips"]  # pyright: ignore[reportAssignmentType]
    both_trips = sum(
        trips.get(k, 0) for k in ("unchanged", "retimed", "platform_changed", "rerouted")
    )
    edges: dict[str, int] = s["edges"]  # pyright: ignore[reportAssignmentType]
    n_edges = sum(edges.values())
    daily: dict[str, object] = s["daily_service"]  # pyright: ignore[reportAssignmentType]

    out = [
        f"# Timetable comparison: {c.old} → {c.new}",
        "",
        f"Network: {net['stations'][0]} → {net['stations'][1]} stations, "
        f"{net['edges'][0]} → {net['edges'][1]} edges, "
        f"{net['avg_daily_edge_trips'][0]:,.0f} → {net['avg_daily_edge_trips'][1]:,.0f} "
        "average daily edge-trips.",
        "",
        f"- Stations: {s['stations']}",
        f"- Lines: {s['lines']}",
        f"- Edges: {s['edges']}  (of {n_edges} distinct links across both)",
        f"- Trips: {s['trips']}",
    ]
    if both_trips:
        out.append(
            f"  - Of the {both_trips:,} trips in both: "
            f"{_pct(trips.get('unchanged', 0), both_trips)} unchanged, "
            f"{_pct(trips.get('retimed', 0), both_trips)} retimed, "
            f"{_pct(trips.get('platform_changed', 0), both_trips)} platform-only changes, "
            f"{_pct(trips.get('rerouted', 0), both_trips)} rerouted (different stations)."
        )
    if daily.get("overlap_dates"):
        out.append(
            f"- Daily service over {daily['overlap_dates']} shared dates "
            f"({daily['overlap_from']} → {daily['overlap_to']}): "
            f"{daily['dates_with_different_service']} differ; mean "
            f"{daily['mean_old_trips_per_day']:,.0f} → "
            f"{daily['mean_new_trips_per_day']:,.0f} trips/day."
        )
    else:
        out.append("- Daily service: the two timetables share no dates.")

    changes = c.tables["edge_changes"]
    for title, frame in (
        ("Biggest frequency gains", changes.head(8)),
        ("Biggest frequency losses", changes.sort("delta_trips_per_day").head(8)),
    ):
        out += ["", f"## {title} (trips/day)", ""]
        for r in frame.iter_rows(named=True):
            out.append(
                f"- {r['source_name']} → {r['target_name']} ({r['mode']}, {r['status']}): "
                f"{r['old_trips_per_day'] or 0:.1f} → {r['new_trips_per_day'] or 0:.1f}"
            )
    return "\n".join(out) + "\n"


def write_comparison(c: Comparison, root: Path | None = None) -> Path:
    directory = (root or compare_root()) / f"{c.old}__{c.new}"
    directory.mkdir(parents=True, exist_ok=True)
    for name, df in c.tables.items():
        df.write_parquet(directory / f"{name}.parquet")
    (directory / "summary.json").write_text(json.dumps(c.summary, indent=2, sort_keys=True))
    (directory / "report.md").write_text(render_markdown(c))
    return directory


def _resolve(version: str) -> str:
    """`first` / `last` -> the oldest / newest transformed Silver snapshot."""
    if version not in ("first", "last"):
        return version
    layout = SilverLayout()
    versions = sorted(
        p.name
        for p in layout.root.iterdir()
        if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
    )
    if not versions:
        raise FileNotFoundError(f"no transformed snapshots under {layout.root}")
    return versions[0] if version == "first" else versions[-1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestion.transform.compare")
    parser.add_argument("old", help="snapshot version, or 'first'")
    parser.add_argument("new", help="snapshot version, or 'last'")
    args = parser.parse_args(argv)
    comparison = compare_snapshots(_resolve(args.old), _resolve(args.new))
    directory = write_comparison(comparison)
    print(render_markdown(comparison))
    print(f"Wrote {directory}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
