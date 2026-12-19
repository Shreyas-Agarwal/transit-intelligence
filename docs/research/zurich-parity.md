# Zürich parity: the contract 4 city view against `v1.0.0`

Snapshot `gtfs_fp2026_20261210`. This is the parity check of [Sprint 07](../roadmap/phase-2/sprint-07/sprint-spec.md), Objective 5: the `zurich-v1` city view ([ADR 0023](../architecture/adr/0023-city-list-and-city-view.md), contract 4, the box of `v1.0.0`) against the output of `v1.0.0` (contract 3, the Zürich subset). It follows the early look in [zurich-city-view.md](zurich-city-view.md).

Run `tools/parity_zurich_v1.py` from the repository root. Contract 3 Silver, which it reads, was deleted on 19/12/2026 after this report was written, so it cannot be run again. Keys are hashes that differ between the contracts, so everything is joined on station ids and mode.

**Result.** Stations, edges and trips per day match, and so does the API's day of trips. Edge weights match on every edge that touches an inside station, and differ on 846 edges between two stations outside the box, where `v1.0.0` was wrong. Four stations change from inside to boundary. Both differences are explained below, and the second also accounts for 28 trips of the API's day.

## What `v1.0.0` is

The site published at `v1.0.0` reads `domains/web/static/data`. Those files are the contract 3 graph of this snapshot exactly: the same 1,580 stations and 4,808 edges by key, and 132,955 weight rows with no value different. So the contract 3 graph stands for the `v1.0.0` output.

## Result by measure

| Measure | `v1.0.0` (contract 3) | `zurich-v1` view | Same? |
| --- | ---: | ---: | --- |
| Stations | 1,580 | 1,580 | Same ids, names, positions and stop counts |
| Inside stations | 847 | 843 | 4 differ (below) |
| Edges (station pair and mode) | 4,808 | 4,808 | Same set |
| `trip_count`, `route_count`, `line_count`, `mean_runtime_s`, `distance_m` | | | Equal on all 4,808 edges |
| Edge weights (edge, weekday, band) | 132,955 rows | 133,564 rows | 113,940 equal; 19,015 differ; 609 only in the view |
| Trips | 276,434 | 276,434 | Same count |
| Trips per day, Monday to Sunday | 20,639.6 / 20,897.8 / 20,916.0 / 20,557.7 / 20,965.5 / 18,007.6 / 14,509.1 | the same | Equal on all seven days |

## Difference 1: edge weights outside the box (a `v1.0.0` fault)

* **Where.** 19,015 weight rows on 846 edges differ, and 609 rows on 10 more edges exist only in the view (`v1.0.0` gave those edges no weights). All 856 edges join two stations outside the box. Of the 80,152 weight rows on edges that touch an inside station, none differs.
* **Direction.** The view is never lower than `v1.0.0`; on some edges it is up to 144 times higher. `avg_daily_trips` differs on 850 edges and totals 326,595 in the view against 310,307 in `v1.0.0` (16,282 more, 5.2%).
* **Cause.** The service calendar of contract 3 was expanded for the subset's trips only, but the graph was built from every hop between the stations those trips reach. A hop made by a trip outside the subset kept its `trip_count` and lost its weight. Contract 4 has the service days of all 91,422 services. Detail in [zurich-city-view.md](zurich-city-view.md).
* **Effect on the site.** Nothing drawn for the inside stations changes. The edges beyond the box, and the weighted measures of the stations at their ends, rise to their true values.

## Difference 2: four stations on the edge of the box

Contract 3 called a station inside when any of its stops was inside the box. Contract 4 uses the station's position ([ADR 0023](../architecture/adr/0023-city-list-and-city-view.md)). Four stations have a stop inside but a position just outside:

| Station | Position | Outside the box by |
| --- | --- | --- |
| Kloten, Hohrainli | 47.46002, 8.581777 | 0.00002° of latitude |
| Kilchberg ZH, Alterszentrum | 47.319893, 8.540751 | 0.0001° of latitude |
| Weiningen ZH, Ausserdorf | 47.417683, 8.439537 | 0.0005° of longitude |
| Binz bei Maur, Bautacher | 47.35836, 8.630034 | 0.00003° of longitude |

The site's `inside` flag follows the view, so the analysis page counts 843 stations where `v1.0.0` counted 847. The 26 edges at these stations have equal weights in both.

## The API's day of trips

The API now reads a city through patterns ([ADR 0019](../architecture/adr/0019-comparison-api.md)). `/api/vehicles?city=zurich-v1&date=2026-12-09` took 1.2 s and 770 MB, and returns 21,532 trips against the 21,560 published at `v1.0.0`. Every trip it returns is in the `v1.0.0` file with the same stations and times. The 28 trips only in `v1.0.0` all call inside the box at one of the four stations of difference 2, and nowhere else, so the view does not hold them.

## Conclusion

The view reproduces the `v1.0.0` Zürich network. Every difference is one of the two above, and neither is a fault of the view. The contract 3 Silver kept for this check has been deleted.
