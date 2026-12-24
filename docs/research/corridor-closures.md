# Closing a corridor (Sprint 08, Objective 8)

What the timetable loses when a rail corridor closes, a service is cut, or nobody can change at a station.
Snapshot `gtfs_fp2027_20261215`, Tuesday 19/01/2027, six departures from 12:00 to 12:25, 25,562 stations in Switzerland.
How a disruption is defined is decided in [ADR 0025](../architecture/adr/0025-disruption-model.md).

**All losses are upper bounds.** A trip that uses a closed link is cancelled from end to end, in both directions. No train
turns short, no replacement bus runs and no other train is added. Losses therefore also appear far from the closure:
closing Lausanne–Genève costs St. Gallen 3.8% of its R(60), because the long-distance trains between them are cancelled whole.

A *journey* is one station, one departure and one place reached within 90 minutes; there are 148.1 million. It counts
once, however many people make it. After a closure a journey is *lost* (over 90 minutes, or impossible), *diverted*
(its route is broken but another one works within 90 minutes) or unchanged. *Later* is the part of the diverted journeys
that arrives later. R(60) is as in [the reachability dataset](reachability-dataset.md).

## Ten corridors and two cuts

| Closed or cut | Trips cancelled | Journeys lost | Diverted | Later | R(60) lost | Stations losing half |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Zürich–Winterthur | 651 | 12.3% | 9.2% | 5.4% | 9.3% | 375 |
| Zürich–Zug | 334 | 6.2% | 4.3% | 2.4% | 3.7% | 90 |
| Lausanne–Genève | 272 | 5.2% | 2.2% | 1.4% | 2.6% | 153 |
| Bern–Thun | 316 | 3.6% | 2.1% | 1.2% | 2.5% | 192 |
| Bern–Fribourg | 205 | 3.4% | 1.7% | 1.0% | 2.0% | 108 |
| Basel–Olten | 306 | 3.8% | 2.0% | 0.9% | 1.9% | 157 |
| Bern–Olten | 218 | 4.3% | 2.7% | 1.4% | 1.6% | 49 |
| Winterthur–St. Gallen | 160 | 3.4% | 2.0% | 1.1% | 1.3% | 6 |
| Lötschberg (Spiez–Visp) | 53 | 0.8% | 0.8% | 0.2% | 0.1% | 0 |
| Gotthard base tunnel | 66 | 0.3% | 0.4% | 0.1% | 0.1% | 0 |
| PostAuto 81 (Chur–Flims–Falera) removed | 86 | 0.1% | 0.0% | 0.0% | 0.1% | 48 |
| Every second Zürich tram removed | 2,198 | 0.4% | 3.3% | 1.7% | 0.9% | 0 |

![The Access page's tables: how much each corridor carries, and what is lost without changes at one station](../assets/closures-corridors.png)

* **Local loss is much larger than the national figure.** Basel–Olten takes 28% of the R(60) of Basel-Landschaft,
  Zürich–Zug 27% of Zug's and 16% of Uri's, Lausanne–Genève 18% of Vaud's, Bern–Thun 17% of Bern's and Bern–Fribourg 16% of
  Fribourg's.
* **The Alpine tunnels score low because of the measure.** Most journeys through them take longer than 90 minutes, so
  they are not counted. This says nothing about their value for long distances.
* **A rural line and a city network fail differently.** Without PostAuto 81, 13 stations are cut off and Trin, Platta
  goes from 194 places to none. With half the trams gone nobody in Zürich is cut off: eight times as many journeys are
  diverted as lost, and the delayed ones arrive 6 minutes later in the middle case.
* **Extra time.** For eight of the ten corridors, a journey that arrives later does so by 14 or 15 minutes in the middle
  case. The slowest tenth lose 24 minutes or more on Bern–Olten and 30 or more on the other seven.

The Gotthard base tunnel closed, in dark mode: few hexagons lose anything within 60 minutes.

![Map of the places lost within 60 minutes with the Gotthard base tunnel closed: small losses around Zug, Schwyz and in Ticino](../assets/closures-gotthard-dark.png)

## Zürich–Winterthur

Sixteen rail links close, among them those through Zürich Flughafen, Kloten and Effretikon, and Stadelhofen–Winterthur.

![Map of the places lost within 60 minutes with Zürich–Winterthur closed: the largest losses are around Zürich, Winterthur and in Thurgau, with smaller ones as far as Genève](../assets/closures-zurich-winterthur.png)

| Departures from | Trips cancelled | Journeys | Lost | Diverted | R(60) lost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Weekday 12:00 | 651 | 148.1 million | 12.3% | 9.2% | 9.3% |
| Weekday 18:00 | 651 | 156.9 million | 11.8% | 9.5% | 9.4% |
| Saturday 12:00 | 659 | 129.0 million | 14.2% | 9.8% | 10.4% |

* **Where.** Thurgau loses 23% of its R(60), Zürich 22%, Aargau 13% and Zug 11%. Winterthur station falls from 2,296
  places to 596. The median station in the country only goes from 156 to 150.5. The map is on the Access page.
* **Extra time.** The middle diverted journey arrives 5 minutes later and one in ten 29 minutes or more. Of those that
  do arrive later, the middle one loses 15 minutes. At 12:00, Zürich HB to Winterthur goes from 22 to 55 minutes, and back
  from 26 to 53.
* **Where the journeys go.** Mostly around the north, through Bülach.

![The Access page with Zürich–Winterthur closed: journeys lost and diverted, and the links and stations that gain the most journeys](../assets/closures-diverted.png)

| Link or station | Journeys before | After |
| --- | ---: | ---: |
| Zürich HB – Zürich Altstetten | 317,745 | 1,247,941 |
| Zürich Altstetten – Dietikon | 114,896 | 973,978 |
| Zürich Oerlikon – Glattbrugg | 222,291 | 845,289 |
| Zürich Enge – Thalwil | 198,260 | 815,322 |
| Embrach-Rorbas – Pfungen | 21,017 | 672,929 |
| Bülach – Embrach-Rorbas | 15,410 | 659,111 |
| Changes at Bülach | 41,376 | 660,445 |
| Changes at Zürich, Bürkliplatz | 38,724 | 354,038 |

The line from Bülach to Winterthur would carry over 30 times as many of these journeys. The engine knows no seats, so
it does not say whether the trains could take them.

One station, Frauenfeld, Aumühle: a median of 314 places within 60 minutes before the closure and 248 after.

![The Access page for Frauenfeld, Aumühle with Zürich–Winterthur closed: places reached, and the count before and after each closure](../assets/closures-frauenfeld.png)

## No changes at one station

Trains still call and people can still start and end there, but nobody can change. The list joins the ten stations with
the highest betweenness and the ten with the most changes, 19 in all; the ten with the largest R(60) loss are shown.

| Station | Rank by betweenness | Rank by changes | Journeys lost | Diverted | R(60) lost | Stations losing half |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Winterthur | 21 | 3 | 3.2% | 2.4% | 2.7% | 107 |
| Zürich HB | 1 | 1 | 5.5% | 7.0% | 2.4% | 1 |
| Bern | 16 | 2 | 3.9% | 2.7% | 1.7% | 27 |
| Aarau | 3,260 | 5 | 2.5% | 1.2% | 1.2% | 112 |
| Zürich Oerlikon | 2,389 | 6 | 0.5% | 2.6% | 1.0% | 0 |
| Biel/Bienne | 1,938 | 7 | 2.3% | 0.7% | 1.0% | 50 |
| Dietikon | 3 | 21 | 0.6% | 1.2% | 0.9% | 33 |
| Olten | 53 | 4 | 3.9% | 1.0% | 0.8% | 39 |
| Zürich Stadelhofen | 5,481 | 10 | 0.5% | 2.4% | 0.8% | 0 |
| Luzern | 1,632 | 8 | 1.5% | 1.1% | 0.6% | 19 |

* **Zürich HB has alternatives, Winterthur and Aarau have fewer.** Zürich HB breaks the most journeys, but more than half of
  them find another route.
* **Luzern matters most locally:** Nidwalden loses 31% of its R(60) and Obwalden 26%.
* **Betweenness is the wrong list for this question.** It is a sample, counts hops and ignores the timetable, so it puts
  four stops on or beside the Arosa line in the top ten whose loss is practically nil. Counting changes made finds the stations that matter.

## One link at each station

For each of the 23,181 stations that reach something, the link most of its trips use is closed.

* **19,612 stations (85%) lose more than half of their R(60)**, and 17,945 reach nothing any more.
* **For most this is true by definition.** At 20,028 stations every trip uses that one link: they are stops on a single
  road or line. What remains is a walk to another stop.
* 1,400 stations lose more than half although they have other links. These are the less obvious weak points.
* The share is highest in Jura (91%) and Basel-Landschaft (89%), and lowest in Basel-Stadt (73%) and Zug (75%).

## Limits

* Departures around midday or 18:00 only; the corridors other than Zürich–Winterthur are run at weekday 12:00 only.
* A link belongs to a corridor if at least 75% of the trains over it call at both of its ends (Zürich HB and Winterthur, say).
  Another threshold gives another set of trips.
* Every place counts the same, and no passenger numbers or capacities are used.
* A change takes a flat 2 minutes, which makes some diversions look easier than they are.
