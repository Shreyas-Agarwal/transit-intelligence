# Delay Cascade Experiments

860,223 holds on Wednesday 09/12/2026 (snapshot `gtfs_fp2026_20261210`), run on 13/12/2026 with the
rules and default assumptions in [delay cascades](../design/delay-cascade.md). "Hit" means another
trip arrives or leaves at least a minute late. 09/12/2026 is a normal week of the timetable that ended
on 12/12/2026.

**Use these to compare places and times, not to predict minutes.**

## Length of delay

Holds between 07:00 and 08:00, 17,222 of each length:

| Held | Reaching nobody | Trips hit, mean | 9 in 10 hit at most | Lateness passed on, mean |
| ---: | ---: | ---: | ---: | ---: |
| 3 min | 71% | 0.6 | 2 | 1 min |
| 5 min | 53% | 1.7 | 5 | 4 min |
| 8 min | 21% | 4.3 | 13 | 14 min |
| 10 min | 17% | 6.3 | 21 | 26 min |
| 15 min | 7% | 12.0 | 43 | 74 min |
| 20 min | 5% | 17.6 | 65 | 151 min |
| 30 min | 1% | 28.7 | 109 | 384 min |

The effect grows much faster than the delay: ten times the hold passes on over 300 times the lateness.
At 30 minutes, 60 cases are still unsettled four hours after the hour, so that row is a lower bound.

## Where along the trip

A tram held for 5 minutes hits 4.6 other trips in the first third of its trip, 3.7 in the middle and
1.6 in the last third. Part of that is place, so compare early and late holds at the same 165 stations:
4.4 against 1.2. An early delay has the whole route to spread along.

Buses hit far fewer (0.15 to 0.22 by third), because here only a bus of the same line has to stay
behind.

## Time of day

The same 2,349 holds (same line, direction and station) exist in every hour from 06:00 to 22:00. At 5
minutes they hit 1.2 trips at 07:00, 0.9 at midday and 0.5 at 22:00.

## Places

Lateness lands in the same three areas, each within 500 m of its busiest station. Share of all lateness
passed on by 5-minute holds at 07:00: Bahnhofstrasse/HB 11%, Bellevue 11%, Paradeplatz 6%. Those are areas; the Delays page ranks
single stations, where the leaders hold about 3% each.

Where delays **start** is a different list. Per hold at 07:00 the most lateness is passed on from
Brunaustrasse and Museum Rietberg (26 minutes), Billoweg (23) and Rennweg (22), not from the big
interchanges.

## How far the assumptions move the results

07:00, against a relaxed set (platform 20 s, no clearance, stop 20 s, headway 30 s) and a strict one
(platform 60 s, headway 90 s):

| Mean trips hit | Relaxed | Default | Strict |
| --- | ---: | ---: | ---: |
| 3 min | 0.3 | 0.6 | 0.8 |
| 5 min | 0.9 | 1.7 | 2.5 |
| 8 min | 2.5 | 4.3 | 6.3 |

The counts change by a factor of about three. The three worst areas are the same in all nine
combinations. This is why the results are stated as comparisons.

Waiting is mostly queueing: platforms account for 12% of the waiting at 5 minutes with the default
assumptions.

## Open

* No check against observed delays: that needs real-time data.
* Passenger boarding data for VBZ would let places be weighed by people rather than trips; it has not
  been downloaded.
* Vehicle blocks exist for 18% of trips nationally, so lateness carried into a vehicle's next trip is
  under-counted.
