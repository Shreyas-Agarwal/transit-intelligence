from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

import ingestion.transform.validate as validate_module

N_SERVICES = 50
N_AGENCIES = 10


def make_feed(n_stops: int, n_routes: int, n_trips: int) -> dict[str, dict[str, pl.DataFrame]]:
    """A valid feed of the given size: `required` and `optional` tables, ten stop times a trip.

    Every 20th stop is a Zurich stop (inside the default boundary box), the rest are in Bern, so
    the derivations have a non-trivial but bounded universe. A trip's ten stops are spread with a
    stride coprime to the number of stops, so they land on varied stops (a mix of Zurich and
    non-Zurich) rather than one repeated stop."""
    n_stop_times = n_trips * 10
    required = {
        "stops": pl.DataFrame(
            {
                "stop_id": [f"S{i}" for i in range(n_stops)],
                "stop_name": [
                    f"Zürich Stop {i}" if i % 20 == 0 else f"Stop {i}" for i in range(n_stops)
                ],
                "stop_lat": [47.37 if i % 20 == 0 else 46.95 for i in range(n_stops)],
                "stop_lon": [8.54 if i % 20 == 0 else 7.45 for i in range(n_stops)],
            }
        ),
        "routes": pl.DataFrame(
            {
                "route_id": [f"R{i}" for i in range(n_routes)],
                "agency_id": [f"A{i % N_AGENCIES}" for i in range(n_routes)],
            }
        ),
        "trips": pl.DataFrame(
            {
                "trip_id": [f"T{i}" for i in range(n_trips)],
                "route_id": [f"R{i % n_routes}" for i in range(n_trips)],
                "service_id": [f"SVC{i % N_SERVICES}" for i in range(n_trips)],
            }
        ),
        "stop_times": pl.DataFrame(
            {
                "trip_id": [f"T{i // 10}" for i in range(n_stop_times)],
                "stop_id": [f"S{((i // 10) * 7 + i % 10) % n_stops}" for i in range(n_stop_times)],
                "stop_sequence": [i % 10 for i in range(n_stop_times)],
            }
        ),
    }
    optional = {
        "agency": pl.DataFrame(
            {
                "agency_id": [f"A{i}" for i in range(N_AGENCIES)],
                "agency_name": [f"Agency {i}" for i in range(N_AGENCIES)],
            }
        ),
        "calendar": pl.DataFrame(
            {
                "service_id": [f"SVC{i}" for i in range(N_SERVICES)],
                # Strings, exactly as Bronze stores them (the contract parses them).
                "monday": ["1"] * N_SERVICES,
                "tuesday": ["1"] * N_SERVICES,
                "wednesday": ["1"] * N_SERVICES,
                "thursday": ["1"] * N_SERVICES,
                "friday": ["1"] * N_SERVICES,
                "saturday": ["0"] * N_SERVICES,
                "sunday": ["0"] * N_SERVICES,
                "start_date": ["20260801"] * N_SERVICES,
                "end_date": ["20260831"] * N_SERVICES,
            }
        ),
        "calendar_dates": pl.DataFrame(
            {
                "service_id": [f"SVC{i % N_SERVICES}" for i in range(N_SERVICES)],
                "date": ["20260805"] * N_SERVICES,
                "exception_type": [1] * N_SERVICES,
            }
        ),
        "frequencies": pl.DataFrame(
            {
                "trip_id": [f"T{i}" for i in range(0, n_trips, n_trips // 10)],
                "start_time": ["06:00:00"] * 10,
                "end_time": ["09:00:00"] * 10,
                "headway_secs": ["600"] * 10,
            }
        ),
    }
    return {"required": required, "optional": optional}


# The size of a national feed's order of magnitude: what the validator's row-count bounds expect.
# Only the tests of those bounds need it.
FULL = make_feed(n_stops=20_000, n_routes=1_000, n_trips=200_000)
# A small feed of the same shape, for everything that runs the pipeline: a whole transform of
# the full one takes about 20 s. It has enough trips (2,000) that one orphaned reference stays
# below the 0.1% reject limit.
SMALL = make_feed(n_stops=400, n_routes=20, n_trips=2_000)


def write_snapshot(root: Path, version: str, tables: dict[str, pl.DataFrame]) -> Path:
    snapshot_dir = root / version
    snapshot_dir.mkdir(parents=True)
    for name, df in tables.items():
        df.write_parquet(snapshot_dir / f"{name}.parquet")
    return snapshot_dir


@pytest.fixture
def good_tables() -> dict[str, pl.DataFrame]:
    """The required tables of a national-sized feed, as the validator's row-count bounds expect.
    Use `small_tables` for anything that runs the pipeline."""
    return dict(FULL["required"])


@pytest.fixture
def optional_tables() -> dict[str, pl.DataFrame]:
    """The optional GTFS tables of a national-sized feed: `agency`, `calendar`,
    `calendar_dates`, `frequencies`."""
    return dict(FULL["optional"])


@pytest.fixture
def small_tables(monkeypatch) -> dict[str, pl.DataFrame]:
    """The required tables of a small feed. The validator's row-count bounds are switched off,
    since they describe a whole country's feed."""
    monkeypatch.setattr(validate_module, "ROW_COUNT_RANGE", {})
    return dict(SMALL["required"])


@pytest.fixture
def small_optional_tables() -> dict[str, pl.DataFrame]:
    return dict(SMALL["optional"])


@pytest.fixture
def bronze_root(tmp_path: Path) -> Path:
    return tmp_path / "bronze" / "static"


@pytest.fixture
def silver_root(tmp_path: Path) -> Path:
    return tmp_path / "silver" / "static"


@pytest.fixture
def graph_root(tmp_path: Path) -> Path:
    return tmp_path / "silver" / "graph"
