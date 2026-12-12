from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform.geometry import SCHEMA, STRAIGHT_LINE, build_edge_geometry

A, B, C = [8.50, 47.36], [8.54, 47.38], [8.58, 47.40]
VIA = [8.52, 47.39]

NODES = pl.DataFrame(
    {
        "station_id": ["a", "b", "c", "lost"],
        "station_lon": [A[0], B[0], C[0], None],
        "station_lat": [A[1], B[1], C[1], None],
    }
)


def _edges(*pairs: tuple[int, str, str]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "edge_key": [k for k, _, _ in pairs],
            "source_station_id": [s for _, s, _ in pairs],
            "target_station_id": [t for _, _, t in pairs],
            "mode": ["tram"] * len(pairs),
        },
        schema={
            "edge_key": pl.Int64,
            "source_station_id": pl.String,
            "target_station_id": pl.String,
            "mode": pl.String,
        },
    )


class _Source:
    name = "test_source"

    def __init__(self, *lines: tuple[int, list]) -> None:
        self.lines = lines

    def shapes(self, edges: pl.DataFrame) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "edge_key": [k for k, _ in self.lines],
                "coordinates": [line for _, line in self.lines],
            },
            schema={"edge_key": SCHEMA["edge_key"], "coordinates": SCHEMA["coordinates"]},
        )


def test_each_edge_is_a_straight_line_from_source_to_target_in_lon_lat_order():
    geometry, counts = build_edge_geometry(NODES, _edges((2, "b", "a"), (1, "a", "b")))

    assert geometry.schema == pl.Schema(SCHEMA)
    assert geometry["edge_key"].to_list() == [2, 1]
    assert geometry["coordinates"].to_list() == [[B, A], [A, B]]
    assert geometry["geometry_source"].to_list() == [STRAIGHT_LINE] * 2
    # 0.04 degrees of longitude and 0.02 of latitude at 47 N.
    assert geometry["length_m"][0] == pytest.approx(3750, rel=0.01)
    assert counts == {"edges_without_geometry": 0, "rejected_edge_shapes": 0}


def test_an_edge_with_an_unlocated_end_is_kept_without_a_line_and_counted():
    geometry, counts = build_edge_geometry(NODES, _edges((1, "a", "lost")))

    assert geometry.row(0) == (1, None, None, None)
    assert counts["edges_without_geometry"] == 1


def test_no_edges_still_has_the_artifact_columns():
    geometry, _ = build_edge_geometry(NODES, _edges())
    assert geometry.schema == pl.Schema(SCHEMA) and geometry.is_empty()


def test_a_source_replaces_only_the_edges_it_draws():
    edges = _edges((1, "a", "b"), (2, "b", "c"))
    straight, _ = build_edge_geometry(NODES, edges)
    geometry, counts = build_edge_geometry(NODES, edges, _Source((1, [A, VIA, B])))

    assert geometry["geometry_source"].to_list() == ["test_source", STRAIGHT_LINE]
    assert geometry["coordinates"].to_list() == [[A, VIA, B], [B, C]]
    assert geometry["length_m"][0] > straight["length_m"][0]
    assert counts["rejected_edge_shapes"] == 0


@pytest.mark.parametrize(
    "line",
    [
        [A],
        [B, A],  # reversed
        [VIA, B],  # does not start at the station
        [A, VIA],  # does not end at the station
        [A, [8.52, None], B],
        [A, [8.52], B],
        [A, [float("nan"), 47.0], B],
        [A, [47.39, 200.0], B],
    ],
)
def test_a_line_that_breaks_the_rules_falls_back_to_the_straight_line(line):
    geometry, counts = build_edge_geometry(NODES, _edges((1, "a", "b")), _Source((1, line)))

    assert geometry["geometry_source"].to_list() == [STRAIGHT_LINE]
    assert geometry["coordinates"].to_list() == [[A, B]]
    assert counts["rejected_edge_shapes"] == 1


def test_two_lines_for_one_edge_and_a_line_for_no_edge_are_refused():
    source = _Source((1, [A, B]), (1, [A, VIA, B]), (99, [A, B]))
    geometry, counts = build_edge_geometry(NODES, _edges((1, "a", "b")), source)

    assert geometry["geometry_source"].to_list() == [STRAIGHT_LINE]
    assert counts["rejected_edge_shapes"] == 2
