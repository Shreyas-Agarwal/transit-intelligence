# Temporal connectivity (Sprint 08, Objective 5)

Snapshot `gtfs_fp2027_20261215`, Tuesday 19/01/2027, Saturday 23/01/2027 and Sunday 24/01/2027. For each of 18 cells
(three day types, first departure 06:00, 09:00, 12:00, 18:00, 21:00 and 23:00) the reachability dataset of
[Objective 3](reachability-dataset.md) was built: six departures five minutes apart, R is the median over them, destinations
are the places in Switzerland. The 18 cells build in about 11 minutes. Statistics below use the 25,563 stations in Switzerland;
a ratio needs the station to reach at least 10 places at its denominator (22,062 do at 12:00 on the weekday).

## Median R(60) of a Swiss station

|          | 06:00 | 09:00 | 12:00 | 18:00 | 21:00 | 23:00 |
| -------- | ----: | ----: | ----: | ----: | ----: | ----: |
| Mon–Fri  | 186.5 | 133.5 | 156.0 | 179.0 |  42.0 |  14.0 |
| Saturday |  60.5 | 120.5 | 116.5 | 108.0 |  38.5 |  21.0 |
| Sunday   |  21.5 |  78.5 |  80.5 |  79.0 |  29.5 |   9.5 |

Share of pairs (origin station, destination place) within 60 minutes, and the Gini of R(60) at resolutions 6 and 7:

|                    |       06:00 |       09:00 |       12:00 |       18:00 |       21:00 |       23:00 |
| ------------------ | ----------: | ----------: | ----------: | ----------: | ----------: | ----------: |
| Mon–Fri pairs      |       1.36% |       1.15% |       1.21% |       1.34% |       0.75% |       0.57% |
| Mon–Fri Gini 6 / 7 | 0.68 / 0.79 | 0.71 / 0.81 | 0.69 / 0.79 | 0.70 / 0.79 | 0.82 / 0.87 | 0.86 / 0.90 |
| Saturday pairs     |       0.84% |       1.07% |       1.06% |       1.02% |       0.73% |       0.61% |
| Sunday pairs       |       0.56% |       0.85% |       0.87% |       0.87% |       0.66% |       0.52% |
| Sunday Gini 6 / 7  | 0.82 / 0.88 | 0.70 / 0.81 | 0.71 / 0.82 | 0.73 / 0.83 | 0.83 / 0.87 | 0.87 / 0.90 |

## Findings

- **Time of day.** The weekday early-morning and evening peaks beat noon (06:00 186.5, 18:00 179, noon 156): the median early ratio R(06:00)/R(12:00) is 1.08.
  After 21:00 the network contracts sharply: the median evening ratio R(21:00)/R(12:00) is 0.52, and at 23:00 a station reaches 14 places in the median.
  The Gini of reach rises from 0.79 at noon to 0.90 at 23:00 (resolution 7).
- **Quiet after 22:00.** 8,836 of the 22,062 stations that have service at noon on a weekday (40%) reach fewer than 10 places within 60 minutes at 23:00;
  7,851 on Saturday and 9,441 on Sunday (43%).
- **Where the evening loss is largest** (median station evening ratio): Appenzell Innerrhoden 0.00, Jura 0.07, Valais 0.10, Graubünden 0.25, Appenzell Ausserrhoden 0.29.
  The smallest loss: Basel-Stadt 0.81, Geneva 0.81, Zürich 0.76, Schaffhausen 0.76, Zug 0.75.
- **Sunday.** At noon a median station reaches 76% of its weekday places (Saturday 92%); the country's total reach is 71% of the weekday's (Saturday 87%).
  The largest drop: Appenzell Innerrhoden 0.00 (most of its stops have no Sunday service), Jura 0.23, Appenzell Ausserrhoden 0.50, Neuchâtel 0.52, Solothurn 0.55.
  Almost no drop: Obwalden 1.00, Uri 1.00, Graubünden 0.97, Nidwalden 0.90, Basel-Stadt 0.89.
- **Last departures.** The median station's last weekday departure is 23:52, Saturday 00:50 (+1) and Sunday 23:53. The cantons whose median station stops earliest on a weekday:
  Appenzell Innerrhoden 19:22, Jura 20:54, Valais 21:26, Glarus 21:54, Graubünden 22:32. The latest departure from which a station still reaches 10 places within 60 minutes
  follows them closely (Appenzell Innerrhoden 19:45, Jura 21:15, Valais 21:45).

## Method and limits

- **Last departure** is the latest departure of the date's own trips from the station (a trip's last stop is an arrival; trips of the neighbouring dates that the engine carries across midnight do not count).
- **Latest useful departure** is searched on a 15-minute grid from 19:00 to 02:00, with one departure per search, so it is a multiple of 15 minutes and counts a walk to a nearby stop; stations that never qualify from 19:00 have none.
- Ratios are medians over stations that reach at least 10 places at the denominator, per canton; a canton's ratio is not the ratio of its medians.
- The grid has one day of each type, in January: school holidays, seasonal lifts and other weeks are not covered. Everything in the dataset's limits (ADR 0024) applies: a flat 2-minute change, no first or last mile, no real time.
