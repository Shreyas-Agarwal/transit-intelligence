# The network without a mode (Sprint 08, Objective 7)

A thought experiment, not a forecast: nobody removes every bus at once, and nothing here replaces what is taken out.
Snapshot `gtfs_fp2027_20261215`, Tuesday 19/01/2027, six departures from 12:00 to 12:25, the 25,563 stations and
23,491 places with a station in Switzerland. R(60) and pairs are as in [the reachability dataset](reachability-dataset.md).

## What is lost

| Without | Median R(60) (156 with all) | Pairs within 60 min lost | Lost among places still served | Stations cut off |
| --- | ---: | ---: | ---: | ---: |
| buses | 0 | 93% | 71% | 18,238 |
| trains | 70.5 | 52% | 51% | 707 |
| trams | 145 | 9.9% | 6.6% | 252 |
| cable cars and funiculars | 154 | 0.9% | 0.6% | 335 |
| ferries | 156 | 0.1% | 0.1% | 5 |

**Read the bus row with care.** Of the 22,422 places with a service, only 2,793 have anything but a bus. The other
19,629 disappear as destinations when the bus goes, and 84% of the lost pairs end at one of them. The fourth column counts
only the places that keep a service: 71% of the pairs that end at one are still lost. Origins go too: 70% of all
reachable pairs start at a place with only a bus.
A station is cut off if it reached a place with all modes and reaches none without this one.

* **Trains matter in Nidwalden, Obwalden, Glarus and Aargau** (75%, 71%, 67% and 66% of pairs lost) and least in Genève (15%),
  Uri (22%) and Basel-Stadt (23%). In Zürich the median R(60) falls from 678 to 187.5.
* **Trams matter in Basel** (54% of pairs in Basel-Stadt, 36% in Basel-Landschaft), then Zürich (19%) and Genève (15%).
  Nine cantons lose nothing. Lausanne's metro is its own mode and is never taken out.
* **Cable cars matter in Valais** (8.7%), Uri (5.7%) and Graubünden (4.0%).

## What the journeys use

42.4 million earliest journeys, one for each station, departure and place reached within 60 minutes.

* 95% ride a bus, 62% a train, 17% a tram, 2% the metro. Use is not dependence: 62% ride a train but 52% of pairs are
  lost without it, and 17% a tram against 9.9%. The rest have another way within the hour.
* **68% ride more than one mode**, from 29% in Uri to 84% in Zürich.
* **65% of the journeys with a train start on a bus.** Highest in Luzern (74%), Schaffhausen, St. Gallen and Solothurn
  (73%); lowest in Obwalden (36%) and Basel-Stadt (40%).

## Getting to a train

The time to the nearest station where a train can be boarded, waiting included, the median over the six departures.
Of the 23,491 places:

* 2,160 (9%) walk to one within 15 minutes, on the feed's own transfers, or are one;
* 2,700 more (11%) get to one by bus within 15 minutes; within 30 it is 10,763 in all. With a bus once an hour, the wait alone is often longer;
* **10,143 (43%) reach none within 30 minutes** by any mode: 71% of the places in Valais, 66% in Graubünden, 65% in Ticino,
  64% in Obwalden, against 17% in Zürich and 2% in Basel-Stadt.

## Places that live off a cable car or a ferry

400 places lose at least half of R(60) without cable cars and funiculars: 151 in Valais, 66 in Graubünden, 64 in Bern. For 354 the cable
car is the only service, so the loss is by definition. The other 46 are the finding: Magglingen (290 places to 92),
Bluche (244.5 to 50) and Crans-Montana (180 to 86), Isérables (111 to 20), and Le Châble with the villages of the Val de Bagnes (52.5 to 20.5).

For ferries it is five: Kehrsiten-Bürgenstock (31 to 9), Bauen, Rütli, Quinten and Quinten Au. **This is a January timetable**, when
most lake boats do not run; summer would give more.

## Where journeys change mode

The share of all changes from one mode to another, by the place where the next vehicle is boarded: Winterthur 2.3%, Zürich Oerlikon 2.3%,
Bern 2.0%, Zürich HB 2.0% (mostly train and tram), Zürich Altstetten 1.5%, Zürich Stadelhofen, Zürich Hardbrücke and Uster 1.4%, Baden 1.3%,
Stettbach 1.2%. Every journey counts once, however many people make it, so this favours regions with many stops close together.

## Method and limits

- Each removal is a full run of the engine with the mode masked, over every station. The run stops if any station reaches more without a mode
  than with it; none does. The journeys are rebuilt from the engine's parent pointers, and a test checks that there is exactly one for each place counted.
- **No walk to the next stop.** Walking is only the feed's transfers. The funicular stops of Zürich, Bern, Lugano and Neuchâtel come out as cut off
  without cable cars, though a tram or bus stop may be a few minutes away. The stations cut off are an upper bound.
- **One earliest journey per pair.** Another may arrive at the same minute with other modes, so the shares by mode depend a little on which one the search keeps.
- The loss to places still served is over all origins, those abroad included, since it is read from the destinations' side.
- One weekday at noon. The engine's limits (ADR 0024) apply.
