# The city views, and Zürich against the contract 3 graph

Snapshot `gtfs_fp2026_20261210`. The `zurich-v1` view, which has the box of `v1.0.0` ([ADR 0023](../architecture/adr/0023-city-list-and-city-view.md)) was compared with the contract 3 Zurich graph that was built from the same feed (`data/silver/graph/gtfs_fp2026_20261210`). This is an early look for the parity check of Sprint 07, Objective 5, not the check itself.

## The cities

Each is a view of this snapshot, with the municipality as its boundary.

| City | Inside stations | Boundary stations | Trips with an inside stop |
| --- | ---: | ---: | ---: |
| `zurich` (municipality and airport) | 480 | 875 | 249,204 |
| `zurich-v1` (box of `v1.0.0`) | 843 | 737 | 276,434 |
| `bern` | 204 | 820 | 155,853 |
| `lausanne` | 205 | 500 | 128,376 |
| `geneve` | 160 | 537 | 167,285 |
| `interlaken` | 22 | 274 | 11,536 |

Each view takes under 4 s and 1 GB. Zürich HB, Flughafen, Oerlikon and Altstetten are inside the
strict Zürich; Kloten, Dübendorf, Wallisellen, Zollikon and Küsnacht are not. All five uses are
`suitable` for every city. The strict Zürich has 363 fewer inside stations than the box.

## What matches in `zurich-v1`

| | Contract 3 | City view |
| --- | ---: | ---: |
| Stations | 1,580 | 1,580 |
| Edges (station pair and mode) | 4,808 | 4,808 |
| Edges with a different `trip_count` | | 0 |

Inside stations: 843. Boundary stations: 737. Trips that call at an inside stop: 276,434. Running the view takes 4 s and 1.0 GB at peak.

## What differs: edge weights, and the cause

`avg_daily_trips` differs on 850 of the 4,808 edges of the contract 3 graph, and 10 more have none. In the `zurich-v1` view it is never lower than in contract 3, and on some edges it is up to 144 times higher.

**Cause.** In contract 3 the service calendar was expanded for the Zurich subset's trips only (`subset.py`, `build_service_days(trips)`), but the graph was built from every hop between the stations those trips reach, whichever trip made it. The weights join a hop's trips to their service days, so a trip outside the subset (a Basel to Leipzig train that never calls in Zürich) had no service days and was dropped. Its hop kept its `trip_count` and lost its weight. The same code ran at `v1.0.0`.

**Where.** All 860 affected edges join two stations outside the box. None of the 2,875 edges that touch an inside station is affected, and neither are the other 1,073 between two outside stations. Together the 850 edges are understated by 16,282 trips a day, 5% of the graph's total of 310,307. One edge was recomputed from the raw tables without the pipeline's weighting code: a rail edge with 19 trips has 1.963 trips a day, which the view gives and contract 3 (0.0136) does not.

**What it means for the site.** What the site shows for the stations inside the box (their busiest-hub strength, the trips on their edges) is unaffected. The boundary edges drawn beyond the box, and the weighted measures of the stations at their ends (PageRank, strength), are understated. Contract 4 has no such gap: its service days cover all 91,422 services, so the fix is to publish data built from it (Objective 5). Fixing contract 3 itself would mean expanding the calendar nationally in a pipeline that cannot hold it.

## Trips per day

Average trips of the city's patterns on each weekday: about 20,600 to 21,000 from Monday to Friday, 18,000 on Saturday and 14,500 on Sunday.

## Limits

* Weights are national, so on a boundary hop they count trips that never enter the city.
* A box includes neighbouring municipalities, as it did before.
