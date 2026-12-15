# Journey Patterns of the Swiss Timetable

What the national feed `gtfs_fp2026_20261210` (10/12/2026) looks like once trips are grouped by the
platforms they call at, measured on 15/12/2026. The tables are described in
[ADR 0022](../architecture/adr/0022-journey-patterns.md).

A **platform pattern** is the ordered list of platforms (`stop_id`) a trip calls at. A **station
pattern** is the same list with each platform replaced by its station.

## Most trips repeat a few patterns

| | Platform patterns | Station patterns |
| --- | ---: | ---: |
| Patterns for 3,051,851 trips | 103,630 | 40,346 |
| Patterns that half of all trips use | 1,710 | 1,371 |
| Patterns that 90% of trips use | 17,068 | 9,946 |
| Patterns used by one trip only | 42,172 | 4,677 |
| Busiest pattern | 9,407 trips | |

A pattern has 13.2 stops on average and 79 at most. The 1,367,952 platform-pattern stops use 72,160 of the
feed's 107,858 stops. Every trip rebuilds exactly from its pattern and `trip_times`: 3,051,851 trips and
49,754,822 events, none different (`verify_patterns`).

## Platforms multiply patterns, and almost all of that is rail

Counting each mode's patterns, by the mode of the trips that use them:

| Mode | Trips | Platform patterns | Station patterns | Ratio |
| --- | ---: | ---: | ---: | ---: |
| Rail | 283,131 | 62,956 | 9,928 | **6.34** |
| Tram | 311,748 | 2,593 | 1,538 | 1.69 |
| Bus | 2,307,197 | 37,097 | 27,977 | 1.33 |
| Metro | 13,091 | 17 | 13 | 1.31 |
| Cable | 80,965 | 668 | 664 | 1.01 |
| Funicular | 51,633 | 121 | 115 | 1.05 |
| Ferry | 3,586 | 440 | 426 | 1.03 |
| Other | 500 | 25 | 24 | 1.04 |

The ratio is platform patterns over station patterns: 1.0 means the platform adds nothing.

* **Rail carries the effect.** It is 9% of trips and 61% of platform patterns. One service that
  stops at platform 3 on one day and platform 7 on another is two platform patterns and one station
  pattern. Six platform patterns to one station pattern is the average for a rail service.
* **Trams are close to station-fixed, but not entirely.** A ratio of 1.69 means some tram services do use
  different platforms for the same station list: the two directions of a line sharing a stop, a short
  turn ending at another bay, or a stop with several bays. It is about 1,000 extra patterns on 312,000 trips.
* **Bus, metro, cable, funicular and ferry** barely change, bus at 1.33 being the largest.

So the platform grain is nearly free for everything except rail, and rail is where the station level
removes most of the noise. A city view of trams or buses can use either level; a national view of rail
should group by station pattern.

## Limits

* One timetable snapshot, covering two timetable years (ADR 0011 counted 1.58 M trips in an earlier one).
* A pattern's mode is that of the trips that use it, so a pattern shared by two modes is counted under both:
  the platform column adds up to 103,917, against 103,630 patterns.
* **Why rail has so many platform patterns was not tested.** The platform changing from day to day for one
  service is the likely cause. It could also be many services sharing one station list through
  different platform combinations along the way. Grouping by service day would tell them apart.
* Station patterns collapse nothing: a hop between two platforms of one station stays as that station
  twice in a row, so the lists keep the positions of the platform pattern.

## Reproducing

Needs the national Silver snapshot (`uv run python -m ingestion.transform latest`). The by-mode
table joins `trip_times` to `trips`, `routes` and the patterns:

```python
import polars as pl

silver = "data/silver/ch-opentransportdata/static/latest/"
stops = pl.read_parquet(silver + "stops.parquet").select("stop_id", "station_id")
patterns = (
    pl.read_parquet(silver + "pattern_stops.parquet")
    .join(stops, on="stop_id", how="left")
    .with_columns(pl.coalesce("station_id", "stop_id").alias("s"))
    .sort("pattern_key", "position")
    .group_by("pattern_key", maintain_order=True)
    .agg(pl.col("s").str.join("|").alias("stations"))
)
by_mode = (
    pl.scan_parquet(silver + "trip_times/bucket=*.parquet")
    .select("trip_id", "pattern_key")
    .join(pl.scan_parquet(silver + "trips.parquet").select("trip_id", "route_id"), on="trip_id")
    .join(pl.scan_parquet(silver + "routes.parquet").select("route_id", "mode"), on="route_id")
    .join(patterns.lazy(), on="pattern_key")
    .group_by("mode")
    .agg(
        pl.col("trip_id").n_unique().alias("trips"),
        pl.col("pattern_key").n_unique().alias("platform_patterns"),
        pl.col("stations").n_unique().alias("station_patterns"),
    )
    .collect(engine="streaming")
)
```

Run it under the memory cap (`systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0`).
