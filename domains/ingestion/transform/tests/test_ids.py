from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform import ids
from ingestion.transform.ids import KeyCollisionError, stable_key, with_stable_key


def test_keys_are_pinned_across_versions():
    # These values must never change: they are persisted in Silver and consumed
    # by the map and the realtime join. A change here is a breaking contract change.
    assert stable_key("stop", "ch:1:sloid:3000") == 4640598239295749
    assert stable_key("station", "8503000") == 4942873106053885
    assert stable_key("edge", "8503000", "8503001", "tram") == 4578427397740318


def test_keys_fit_in_a_javascript_safe_integer():
    assert all(0 <= stable_key("stop", f"S{i}") < 2**53 for i in range(1000))


def test_kind_namespaces_the_hash():
    assert stable_key("stop", "8503000") != stable_key("station", "8503000")


def test_part_boundaries_matter():
    assert stable_key("edge", "ab", "c") != stable_key("edge", "a", "bc")


def test_with_stable_key_adds_int64_and_shares_keys_for_equal_natural_keys():
    df = pl.DataFrame({"agency": ["A", "A", "B"], "name": ["S1", "S1", "S1"]})
    out = with_stable_key(df, "line_key", "line", ["agency", "name"])
    assert out.schema["line_key"] == pl.Int64
    assert out["line_key"][0] == out["line_key"][1] != out["line_key"][2]


def test_collision_between_distinct_natural_keys_fails_loudly(monkeypatch):
    monkeypatch.setattr(ids, "stable_key", lambda kind, *parts: 7)
    with pytest.raises(KeyCollisionError):
        with_stable_key(pl.DataFrame({"id": ["a", "b"]}), "k", "stop", ["id"])
