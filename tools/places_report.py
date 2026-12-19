"""Report of Sprint 08, Objective 1: how many stations collapse into places.

Reads `nodes`, `transfer_edges`, `places` and `station_place` of one graph snapshot, checks that
the stored places equal a fresh `build_places`, and prints the national and per-city counts, the
ten largest places, the longest spans, and a random sample of fifty merged places with their
members. Run from the repository root:
`uv run --project domains/ingestion/transform python tools/places_report.py [snapshot]`.
"""

import sys
from pathlib import Path

import polars as pl

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "domains/ingestion/transform")
)

from ingestion.transform.city import load_cities
from ingestion.transform.places import build_places

ROOT = Path(__file__).resolve().parent.parent
GRAPH = ROOT / "data/silver/ch-opentransportdata/graph"


def main(snapshot: str) -> None:
    graph = GRAPH / snapshot
    nodes = pl.read_parquet(graph / "nodes.parquet")
    places, station_place = build_places(
        nodes, pl.read_parquet(graph / "transfer_edges.parquet")
    )
    assert places.equals(pl.read_parquet(graph / "places.parquet")), (
        "stored places differ"
    )
    assert station_place.equals(pl.read_parquet(graph / "station_place.parquet"))
    pl.Config.set_tbl_rows(80)
    pl.Config.set_tbl_width_chars(170)
    pl.Config.set_fmt_str_lengths(48)

    merged = places.filter(pl.col("n_stations") > 1)
    print(f"snapshot {snapshot}")
    print(f"stations {nodes.height}, places {places.height}")
    print(
        f"places with several stations {merged.height}, stations in them {merged['n_stations'].sum()}"
    )
    print(places["n_stations"].value_counts().sort("n_stations"))

    print("\nper city: stations, places, collapse")
    for city in load_cities().values():
        inside = nodes.filter(city.boundary.contains("station_lat", "station_lon"))
        ids = inside.join(station_place, on="station_id")["place_id"].n_unique()
        print(
            f"{city.id:12} {inside.height:6} {ids:6} {1 - ids / max(inside.height, 1):6.1%}"
        )

    names = nodes.select("station_id", "station_name", "n_stops")
    print("\nten largest places")
    for row in (
        places.sort("n_stations", descending=True).head(10).iter_rows(named=True)
    ):
        members = station_place.filter(pl.col("place_id") == row["place_id"]).join(
            names, on="station_id"
        )
        print(
            row["place_id"],
            row["place_name"],
            row["n_stations"],
            f"span {row['span_m']:.0f} m",
        )
        print("   ", "; ".join(members["station_name"]))
    print("\nlongest spans")
    print(
        places.sort("span_m", descending=True)
        .head(8)
        .select("place_id", "place_name", "n_stations", "span_m")
    )
    print("\nrandom sample of fifty merged places")
    for row in merged.sample(50, seed=1).sort("place_id").iter_rows(named=True):
        members = station_place.filter(pl.col("place_id") == row["place_id"]).join(
            names, on="station_id"
        )
        print(
            row["place_id"],
            f"span {row['span_m']:.0f} m:",
            "; ".join(members["station_name"]),
        )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "gtfs_fp2027_20261215")
