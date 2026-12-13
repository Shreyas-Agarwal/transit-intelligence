# Weak Points of the Zurich Network

Measured on 13/12/2026 from snapshot `gtfs_fp2026_20261210`, contract 3, with the method in
[network resilience](../design/network-resilience.md). Averages run over the snapshot's calendar,
14/12/2025 to 17/12/2026, so they describe the timetable year that ended on 12/12/2026.

The largest connected part has 1,528 stations on weekdays; 847 stations are inside the region.

## How much the walking limit matters

Weekdays, all day:

| Walks counted | Single points of failure | Only links across | Departures behind them |
| --- | ---: | ---: | ---: |
| Listed transfers only | 58 | 51 | 1.9% |
| Up to 250 m | 43 (2.8% of stations) | 28 (1.4% of links) | 1.4% |
| Up to 400 m | 20 | 8 | 0.7% |

The count falls by two thirds between the first and last row. Any statement about fragility has to say
what walking it allows.

## By time of day

Single points of failure, walks up to 250 m:

| Day | All day | Night | 06–09 | 09–16 | 16–19 | 19–24 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mon–Fri | 43 | 64 | 44 | 57 | 47 | 43 |
| Saturday | 36 | 31 | 50 | 53 | 52 | 48 |
| Sunday | 51 | 59 | 57 | 53 | 54 | 56 |

Fewer links run within a band than over a whole day, so most bands have more weak points than the
all-day view.

## Where they are

The closures that cut off most, Mon–Fri all day, walks up to 250 m:

| Closed station | Stations cut off | Trips a day behind it |
| --- | ---: | ---: |
| Dübendorf, Bettlistrasse | 12 (some outside the region) | 1,125 |
| Regensdorf, Gemeindehaus | 6 | 199 |
| Regensdorf, Altersheim | 5 | 154 |
| Regensdorf, Feldblumenstrasse | 4 | 109 |
| Zürich Affoltern, Bahnhof | 3 | 549 |
| Zürich, Binz | 3 | 391 |

They are branch ends on the edge of the region.

## Important is not fragile

The most central stations by betweenness are Oerlikon Bahnhof Nord, ETH/Universitätsspital, Oerlikon
Bahnhof Ost, Bellevue and Bürkliplatz. None of the twelve most central is among the ten worst single
points of failure: the centre has other ways round.

## What these figures do not say

They describe the shape of the timetable. They carry no passenger numbers, disruption history or
capacity, and a closure removes links without moving any vehicle.
