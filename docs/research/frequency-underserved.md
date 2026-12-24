# Frequency, mode dependency and underserved places (Sprint 08, Objective 6)

Snapshot `gtfs_fp2027_20261215`; Tuesday 19/01/2027, Saturday 23/01/2027 and Sunday 24/01/2027. Departures come from the
timetable alone (a stop that is not the last of its trip); reach is the weekday 12:00 dataset of
[Objective 3](reachability-dataset.md). 2,098 municipalities (swissBOUNDARIES3D, 2027 edition), of which 2,058 contain a
station; 2,055 have a weekday departure. A municipality with several stations is read through one: reach from its
best-reaching station, departures per hour from its busiest. No population weighting.

## Service frequency

The rate is departures per hour from 06:00 to 22:00 at the busiest station. The median municipality has **4.5** a weekday. The
lowest with any service (weekday): Croy VD 0.1 (2 departures a day), Oeschenbach BE 0.3, Campo (Vallemaggia) TI 0.4,
Walterswil (BE) 0.4, Châtillon (FR) 0.5, Trient VS 0.5, Les Enfers JU 0.6, Saxeten BE 0.6, Binn VS 0.7, Romont (BE) 0.7.
Three municipalities have a station and no departure at all on the weekday (Hellsau and Höchstetten BE, Gottlieben TG).

## Mode dependency

- **1,066 of 2,058 municipalities (52%) have only a bus** on a weekday. By canton: Vaud 194 of 293, Bern 142 of 302, Aargau 120
  of 194, Fribourg 75 of 117, Solothurn 71 of 102, Zürich 71 of 160, Ticino 64 of 100. As a share of its municipalities:
  Basel-Landschaft 52 of 86, Schaffhausen 18 of 26, Jura 30 of 51, Vaud 66%.
- **A station with trains on some of the three days only: five municipalities**, each with trains on one of three: Buckten, Diepflingen,
  Läufelfingen and Rümlingen (BL, the Läufelfingen line) and Trimbach SO. All five have trains on the weekday only (about 40 a day), none on Saturday or Sunday. No other municipality with a station has trains on some days only.
- Shares of departures by mode per municipality and canton are in `municipalities.parquet` and `cantons.parquet`.

## The lowest tenth of R(60)

The 207 municipalities (10.1%) whose best station reaches **30.5 places or fewer** within 60 minutes at 12:00 (the cut is the
10th percentile; ties put it a little above a tenth). What they share, against all municipalities:

| | lowest tenth | all |
| --- | ---: | ---: |
| bus is the only mode | 78% | 52% |
| median departures per hour | 1.9 | 4.5 |
| no hub reached within four hours | 13% | 1.7% |
| within 5 km of the border | 18% | 17% |
| median distance to the border | 17.0 km | 18.0 km |

- **Mountains, not the border.** The border explains nothing: the shares are the same. The tenth is concentrated in the Alpine and Jura
  cantons: Valais 36 of 117 municipalities (31%), Graubünden 22 of 100 (22%), Jura 13 of 51 (25%), Fribourg 19 of 117 (16%),
  Ticino 13 of 100, Vaud 31 of 293 (11%), Bern 29 of 302 (10%). Aargau, 7 of 194 (3.6%), has hardly any. There is no terrain data
  in this sprint, so "valleys" is read from the cantons; Sprint 09 adds terrain.
- **One bus every two hours or fewer**: half of the tenth has under two departures an hour.
- A low reach is mostly a *low frequency on a bus line* rather than a missing one: 87% of the tenth reach a hub within four hours.

## The index

Five components, each a percentile rank among the municipalities (higher is better), published as columns `c_reach`, `c_frequency`,
`c_modes`, `c_service_hours`, `c_hub_changes`; `index` is their mean times 100, **equal weights of 1/5, not tuned**. `c_reach` is the mean of the
ranks of R(30), R(60) and R(90); `c_hub_changes` ranks the median number of vehicle changes to the ten hubs (a municipality that reaches none within
four hours scores 0). The ten hubs, the cities with the most weekday departures (the timetable has no population): Zürich HB, Bern,
Lausanne, Genève, Basel, Luzern, Winterthur, St. Gallen, Fribourg/Freiburg, Baden.

Highest: Lausanne 98.0, Renens VD 97.9, Basel 97.4, Genève 97.2, St. Gallen 97.1. Lowest: the three without service, then Croy 6.1,
Campo (Vallemaggia) 6.2, Bedretto 6.3.

## Method and limits

- **Hubs.** "The ten largest places" is not known from a timetable; departures stand in for size, and a city's stops are told by the first word
  of the name. Departures also rank Baden above Lugano or Biel; a population list (Sprint 09) would change the list.
- A hub trip is the median over six departures at 12:00 of the earliest arrival at any stop of the hub's place, within four hours.
  Changes are vehicles minus one, over the departures that reach it, and only if at least three of six do.
- Municipalities are read through one station: a large municipality with a poorly served centre and a well-served one is shown by the
  better. Only municipalities with a station are drawn, 2,058 of 2,098.
- One day of each type, in January; the engine's limits (ADR 0024) apply, in particular no walk to or from a stop beyond the
  engine's foot links and no real time.
- Municipal polygons are simplified to about 200 m: a station near a line can be given the neighbour.
