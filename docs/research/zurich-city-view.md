# The Zürich view against the contract 3 graph

Snapshot `gtfs_fp2026_20261210`. The Zürich view ([ADR 0023](../architecture/adr/0023-city-list-and-city-view.md)) was compared with the contract 3 Zurich graph that was built from the same feed (`data/silver/graph/gtfs_fp2026_20261210`). This is an early look for the parity check of Sprint 07, Objective 5, not the check itself.

## What matches

| | Contract 3 | City view |
| --- | ---: | ---: |
| Stations | 1,580 | 1,580 |
| Edges (station pair and mode) | 4,808 | 4,808 |
| Edges with a different `trip_count` | | 0 |

Inside stations: 843. Boundary stations: 737. Trips that call at an inside stop: 276,434. Running the view takes 4 s and 1.0 GB at peak.

## What differs: edge weights

`avg_daily_trips` differs on 712 of the 4,808 edges. In the view it is never lower than in contract 3, and on some edges it is up to 144 times higher. The other 4,096 edges (85%) are unchanged.

One edge was recomputed from the raw tables, without the pipeline's weighting code: a rail edge with 19 trips. Counting the trips on its hop, their service days and the dates of each weekday gives 1.963 trips a day on average. The view says 1.963 and contract 3 says 0.0136. So for this edge the contract 4 weight is the right one and the contract 3 weight is wrong.

The service days of the two are the same: every service has the same number of dates. The cause of the difference in contract 3 was not found, and only this one edge was recomputed by hand. Objective 5 has to explain the other 711.

## Trips per day

Average trips of the city's patterns on each weekday: about 20,600 to 21,000 from Monday to Friday, 18,000 on Saturday and 14,500 on Sunday.

## Limits

* Weights are national, so on a boundary hop they count trips that never enter the city.
* A box includes neighbouring municipalities, as it did before.
