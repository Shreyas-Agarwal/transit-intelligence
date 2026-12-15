from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform import ids
from ingestion.transform.ids import KeyCollisionError, stable_key, with_stable_key
from ingestion.transform.source import DEFAULT_SOURCE_ID as SRC


def test_keys_are_pinned_across_versions():
    # These values must never change: they are persisted in Silver and consumed
    # by the map and the realtime join. A change here is a breaking contract change
    # (contract 4 added the source namespace, which moved all of them once).
    assert stable_key(SRC, "stop", "ch:1:sloid:3000") == 8683354066457178
    assert stable_key(SRC, "station", "8503000") == 8055971017881842
    assert stable_key(SRC, "edge", "8503000", "8503001", "tram") == 5367348788886603


def test_keys_fit_in_a_javascript_safe_integer():
    assert all(0 <= stable_key(SRC, "stop", f"S{i}") < 2**53 for i in range(1000))


def test_kind_namespaces_the_hash():
    assert stable_key(SRC, "stop", "8503000") != stable_key(SRC, "station", "8503000")


def test_part_boundaries_matter():
    assert stable_key(SRC, "edge", "ab", "c") != stable_key(SRC, "edge", "a", "bc")


def test_the_source_namespaces_a_key():
    assert stable_key("a", "stop", "1") != stable_key("b", "stop", "1")


def test_with_stable_key_adds_int64_and_shares_keys_for_equal_natural_keys():
    df = pl.DataFrame({"agency": ["A", "A", "B"], "name": ["S1", "S1", "S1"]})
    out = with_stable_key(df, "line_key", "line", ["agency", "name"], SRC)
    assert out.schema["line_key"] == pl.Int64
    assert out["line_key"][0] == out["line_key"][1] != out["line_key"][2]


def test_collision_between_distinct_natural_keys_fails_loudly(monkeypatch):
    monkeypatch.setattr(ids, "stable_key", lambda source, kind, *parts: 7)
    with pytest.raises(KeyCollisionError):
        with_stable_key(pl.DataFrame({"id": ["a", "b"]}), "k", "stop", ["id"], SRC)


def test_null_and_empty_string_are_different_keys():
    assert stable_key(SRC, "line", None) != stable_key(SRC, "line", "")


def test_a_delimiter_inside_a_part_cannot_forge_another_key():
    assert stable_key(SRC, "edge", "a\x1fb", "c") != stable_key(SRC, "edge", "a", "b\x1fc")
    assert stable_key(SRC, "edge", "a\x01", "b") != stable_key(SRC, "edge", "a", "\x01b")
