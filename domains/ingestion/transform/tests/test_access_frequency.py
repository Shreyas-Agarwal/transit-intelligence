"""Frequency, mode dependency and the index, on small made-up timetables."""

import polars as pl

from ingestion.transform import access_frequency as freq

DAYS = ["weekday", "saturday", "sunday"]
MODES = ["bus", "rail"]


def _hourly() -> pl.DataFrame:
    rows = []
    # Station 1: rail and bus all day on every day type. Station 2: bus only, one departure at 07h.
    # Station 3: rail on the weekday only.
    for day in DAYS:
        for hour in range(6, 22):
            rows.append((1, day, hour, "rail", 2))
            rows.append((1, day, hour, "bus", 2))
    rows.append((2, "weekday", 7, "bus", 1))
    rows.append((3, "weekday", 8, "rail", 4))
    return pl.DataFrame(
        rows,
        schema={
            "station_idx": pl.Int32,
            "day": pl.String,
            "hour": pl.Int32,
            "mode": pl.String,
            "departures": pl.Int64,
        },
        orient="row",
    )


def test_station_metrics_rate_hours_and_rail_days() -> None:
    out = freq.station_metrics(_hourly(), MODES, DAYS).sort("station_idx")
    one, two, three = out.to_dicts()
    assert one["dep_weekday"] == 64
    assert one["dph_weekday"] == 4.0
    assert one["hours_weekday"] == 16
    assert one["rail_days"] == 3
    assert two["dph_weekday"] == 1 / 16
    assert two["dep_rail_weekday"] == 0
    assert two["rail_days"] == 0
    assert three["rail_days"] == 1
    assert three["dep_saturday"] == 0


def test_hubs_count_a_city_once_by_its_busiest_place() -> None:
    stations = pl.DataFrame({"station_idx": [1, 2, 3, 4], "dep_weekday": [50, 40, 30, 10]})
    base = pl.DataFrame(
        {"station_idx": [1, 2, 3, 4], "place_idx": [10, 11, 12, 13], "dest": [True] * 4}
    )
    places = pl.DataFrame(
        {
            "place_idx": [10, 11, 12, 13],
            "place_name": ["Zürich HB", "Zürich Oerlikon", "St. Gallen", "Basel, Bahnhof"],
        }
    )
    hubs = freq.choose_hubs(stations, base, places, n=3)
    assert hubs["place_idx"].to_list() == [10, 12, 13]
    assert hubs["departures"].to_list() == [50, 30, 10]


def _stations() -> pl.DataFrame:
    def row(idx: int, bfs: int, r60: float, bus: int, rail: int, hubs: int) -> dict[str, object]:
        dep = bus + rail
        out: dict[str, object] = {
            "station_idx": idx,
            "bfs": bfs,
            "r30": r60 / 2,
            "r60": r60,
            "r90": r60 * 2,
            "hours_weekday": 16 if dep else 0,
            "hubs_reached": hubs,
            "hub_changes": 1.0 if hubs else None,
            "hub_minutes": 60.0 if hubs else None,
            "border_km": 10.0,
            "dep_weekday": dep,
            "dep_saturday": dep,
            "dep_sunday": dep,
            "dph_weekday": dep / 16,
            "dph_saturday": dep / 16,
            "dph_sunday": dep / 16,
            "dep_bus_weekday": bus,
            "dep_rail_weekday": rail,
            "dep_rail_saturday": rail,
            "dep_rail_sunday": rail if bfs != 3 else 0,
        }
        return out

    return pl.DataFrame(
        [
            row(1, 1, 300.0, 20, 40, 10),  # a town on the railway
            row(2, 2, 20.0, 8, 0, 0),  # a village with a bus and no hub
            row(3, 3, 90.0, 10, 10, 5),  # rail on the weekday and Saturday only
            row(4, 1, 5.0, 3, 0, 1),  # a second, weaker station in the first town
        ]
    )


def test_municipality_table_flags_bus_only_and_partial_rail() -> None:
    names = pl.DataFrame(
        {"bfs": [1, 2, 3], "name": ["A", "B", "C"], "canton": ["ZH", "GR", "GR"]},
        schema={"bfs": pl.Int32, "name": pl.String, "canton": pl.String},
    ).with_columns(pl.col("bfs").cast(pl.Int32))
    stations = _stations().with_columns(pl.col("bfs").cast(pl.Int32))
    rows = freq.municipality_table(stations, MODES, DAYS, names).sort("bfs")
    a, b, c = rows.to_dicts()
    assert a["stations"] == 2
    assert a["best_station"] == 1  # the station with the larger R(60) stands for the municipality
    assert a["dep_weekday"] == 63
    assert not a["bus_only"] and not a["rail_partial"]
    assert b["bus_only"] and b["rail_days"] == 0
    assert c["rail_partial"] and c["rail_days"] == 2
    assert b["share_bus"] == 1.0 and a["share_rail"] == 40 / 63
    # A municipality that reaches no hub scores nothing on that component.
    assert b["c_hub_changes"] == 0.0
    # The score is the equal-weight mean of the five components, scaled to 100.
    parts = sum(a[f"c_{k}"] for k in freq.COMPONENTS)
    assert abs(a["index"] - parts / 5 * 100) < 1e-9
    assert a["index"] > c["index"] > b["index"]
