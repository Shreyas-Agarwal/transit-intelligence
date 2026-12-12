from __future__ import annotations

import polars as pl

from ingestion.transform.modes import mode_family


def _modes(values: list[str | None]) -> list[str]:
    return pl.DataFrame({"t": values}).select(mode_family(pl.col("t")).alias("m"))["m"].to_list()


def test_swiss_extended_route_types():
    assert _modes(["109", "900", "700", "800", "1000", "1300", "1400", "401"]) == [
        "rail", "tram", "bus", "bus", "ferry", "cable", "funicular", "metro",
    ]  # fmt: skip


def test_basic_gtfs_route_types():
    assert _modes(["0", "1", "2", "3", "4", "7"]) == [
        "tram", "metro", "rail", "bus", "ferry", "funicular",
    ]  # fmt: skip


def test_unknown_or_missing_is_other_never_an_error():
    assert _modes(["1700", "9999", "abc", None]) == ["other"] * 4
