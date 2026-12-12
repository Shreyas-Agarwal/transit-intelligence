"""Identifier policy (ADR 0015).

Two kinds of identifier, deliberately kept apart:

* **Natural keys** — the feed's own `stop_id`, `trip_id`, `route_id`, and the
  Swiss `didok` station number. They are never replaced or rewritten: GTFS-RT
  refers to trips and stops by exactly these strings, so the realtime join
  depends on them.
* **Derived keys** (`*_key`) — compact 53-bit integers hashed from a natural
  key, for cheap joins, compact Parquet and map/browser use. 53 bits so they
  survive a round trip through a JavaScript `number` (DuckDB WASM, MapLibre),
  and signed-Int64-safe in Parquet.

The hash is a fixed, documented algorithm (BLAKE2b, 8-byte digest, masked to 53
bits, over `kind` + the unit-separated natural-key parts) — **not** Polars'
`hash()`, which is explicitly not stable across Polars versions. The same
natural key therefore always produces the same derived key, across snapshots,
machines and library upgrades. Every derivation checks for collisions and
fails loudly rather than producing two entities with one key.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import polars as pl

_MASK_53 = (1 << 53) - 1


class KeyCollisionError(RuntimeError):
    """Two distinct natural keys hashed to the same derived key."""


def stable_key(kind: str, *parts: str | int | None) -> int:
    """Deterministic 53-bit key for the natural key `parts` of entity `kind`.
    `kind` namespaces the hash so a stop and a station sharing a string never
    share a key."""
    h = hashlib.blake2b(digest_size=8)
    h.update(kind.encode())
    for part in parts:
        h.update(b"\x1f")
        h.update(b"" if part is None else str(part).encode())
    return int.from_bytes(h.digest(), "big") & _MASK_53


def with_stable_key(df: pl.DataFrame, name: str, kind: str, cols: Sequence[str]) -> pl.DataFrame:
    """Adds Int64 column `name` = `stable_key(kind, *cols)` per row, raising
    `KeyCollisionError` if two different natural keys collide. Rows that share
    the same natural key (e.g. many routes of one line) legitimately share a
    key."""
    seen: dict[int, tuple[object, ...]] = {}
    keys: list[int] = []
    for row in df.select(list(cols)).iter_rows():
        key = stable_key(kind, *row)
        if seen.setdefault(key, row) != row:
            raise KeyCollisionError(
                f"{kind}: natural keys {seen[key]!r} and {row!r} both hash to {key}"
            )
        keys.append(key)
    return df.with_columns(pl.Series(name, keys, dtype=pl.Int64))
