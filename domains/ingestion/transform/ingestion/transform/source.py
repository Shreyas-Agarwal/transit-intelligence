"""The data source a run belongs to (contract 4).

A `source_id` names a publisher, not a country, since one country can have several feeds. It is
part of every Bronze, Silver and diagnostics path and of every derived key, so a second feed never
collides with this one and adding it later needs no re-keying.
"""

from __future__ import annotations

import os

DEFAULT_SOURCE_ID = "ch-opentransportdata"


def source_id() -> str:
    """`GTFS_S_SOURCE_ID`, else the Swiss national feed."""
    value = os.environ.get("GTFS_S_SOURCE_ID", DEFAULT_SOURCE_ID)
    if not value or "/" in value or value.startswith("."):
        raise ValueError(f"GTFS_S_SOURCE_ID {value!r} cannot be used as a directory name")
    return value
