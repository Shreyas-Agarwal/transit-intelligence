# Places, and the timetable year for Sprint 08

Snapshot `gtfs_fp2027_20261215`, contract 4. Deliverables of Objective 1 of
[Sprint 08](../roadmap/phase-2/sprint-08/sprint-spec.md). Regenerate the numbers with
`tools/places_report.py`.

## The snapshot

| | |
| --- | --- |
| Dataset | `timetable-2027-gtfs2020` (the timetable year that began on 13/12/2026) |
| Valid | 13/12/2026 – 11/12/2027 |
| Trips, stop times | 1,183,974 and 19,120,542 (one timetable year; the 2026 snapshot spanned two) |
| Transform | 2 min 7 s, 1.95 GB peak under the 3 GB cap |
| Graph | 34,735 stations, 81,978 edges |

The previous snapshot, `gtfs_fp2026_20261210`, has a calendar that ends on 17/12/2026.

## The three dates

Trips that run on each date, against the same weekday in the weeks around it. Late January has
no holiday, and the weeks from 21/12/2026 to 06/01/2027 differ visibly, so they were not used.

| Day type | Date | Trips | The same weekday a week before and after |
| --- | --- | ---: | --- |
| Weekday | Tuesday 19/01/2027 | 205,444 | 205,414 and 205,586 |
| Saturday | 23/01/2027 | 166,818 | 167,224 and 166,978 |
| Sunday | 24/01/2027 | 134,373 | 134,601 and 134,639 |

Each is within 0.2% of its neighbours. Cantonal school holidays in February were avoided by
staying in January.

## Places

A place is a set of stations that a traveller would call one place. Two stations are joined when
they have the same normalised name (case, accents and punctuation removed) within 500 m, or a
feed walking transfer shorter than 200 m links them; places are the closure of those links.
Code: `ingestion/transform/places.py`; written with the graph as `places` and `station_place`.

| | Count |
| --- | ---: |
| Stations | 34,735 |
| Places | 32,535 |
| Places with several stations | 1,814 (4,014 stations) |
| Largest place | 9 stations |
| Longest span (farthest two members) | 640 m |

Places by number of stations: 1: 30,721; 2: 1,513; 3: 245; 4: 40; 5: 9; 6: 4; 7, 8 and 9: one each.

Stations and places inside each city boundary (places counted once if a place straddles the
line):

| City | Stations | Places | Collapse |
| --- | ---: | ---: | ---: |
| Zürich | 478 | 434 | 9.2% |
| Zürich (v1 box) | 837 | 754 | 9.9% |
| Bern | 200 | 178 | 11.0% |
| Lausanne | 200 | 173 | 13.5% |
| Genève | 158 | 143 | 9.5% |
| Interlaken | 22 | 17 | 22.7% |
| Basel | 171 | 165 | 3.5% |
| Switzerland | 25,548 | 23,478 | 8.1% |

### What was looked at

* **The ten largest places** are all one place to a person: Lugano (the station, the funicular,
  the FLP and the bus stops around it), Locarno, Zug, Chur, Montreux, Sierre, and Zürich HB with
  its three tram and bus stops and the Landesmuseum boat stop. Lausanne is the exception below.
* **A random fifty** of the merged places (seed 1) were read, with their members. Most are a
  station with its bus stop, or with its cable car, funicular or boat landing (Lauterbrunnen,
  Le Pont, Gaffia). A few are two nearby stops of one settlement that the feed links by a transfer
  and that carry different names ("Vadura, Ragol" and "Pfäfers, Eselrank"; "Hitzkirch, Dorf" and
  "Hitzkirch, Schulhaus"). None joined two settlements. Nothing was a clear error.
* **Chains do not run away.** The longest span is 640 m (Collombey), under the 500 m name radius
  chained twice. Nothing is cut, and `span_m` stays in the table to make a chain visible.

### Limits

* **The place name is the name of its main station** (the one with most platforms), so it can be
  a bus stop: the place around Lausanne-Chauderon is called "Lausanne, Boston". The `place_id` is
  the stable handle, and the name is a label. Not fixed.
* **A big city centre is several places.** Lausanne gare and the Chauderon cluster are 1 km apart
  and stay two places; a city with many distinct neighbourhood stops has more places than a
  town of the same size. That is a consequence of counting places and not people.
* **Different names, no feed transfer, further than 200 m** stay apart even if a person would
  call them one stop. The feed's transfers are the only source of such links.
* **Places have no identity across snapshots**, like platforms (ADR 0022).
* **Foreign stations** are places like any other; they are not weighted differently.
