# The routing engine: spike, validation and run times

Snapshot `gtfs_fp2027_20261215`, Tuesday 19/01/2027. Deliverable of Objective 2 of
[Sprint 08](../roadmap/phase-2/sprint-08/sprint-spec.md); the decisions are in
[ADR 0024](../architecture/adr/0024-routing-engine.md).

## The spike: is it fast enough?

The spec feared hours to days on one core and made the whole plan depend on a spike. Answer: it is
not close.

| | |
| --- | --- |
| Input for the date | 34,735 stations, 18,361 routes, 366,328 trips (216,222 without the lifts below) |
| Load, build | 0.21 s and 0.08 s (115 MB peak) |
| One query (200 origins, 12:00, 90 min, 6 rounds) | 0.4 ms mean, 1.4 ms at the 95th percentile, 2.5 ms worst |
| All origins, 6 departures (208,410 queries), 16 threads | 28 s, 290 MB peak |
| The 18 time and day cells of Objective 5 | about 8.5 minutes |
| Building the input for a date (Python) | 2.8 s, 540 MB |

Every station can be an origin. The spec's fallbacks (places only, a sample) are not needed. The
estimate "many core-days" was wrong by three orders of magnitude, because a search stops at 90
minutes and reaches a few hundred places, not the country.

## Validation

1. **Against an independent search.** A label-setting search over the original trips, with none of the
   engine's structure (no routes, no splitting, no rounds), on 400 random timetables with overtaking
   trips, repeated stations and chained transfers, for every origin and three departures each: every
   earliest arrival is equal. The same with buses removed and with rail only (200 timetables each).
   Every journey found is rebuilt leg by leg and checked: legs connect, every ride is a real trip
   leaving and arriving when it says, a change has its time.
2. **Invariants.** More rounds never make an arrival later; nothing arrives before it left; nothing is
   reached beyond the horizon.
3. **Five journeys on the real feed**, from Zürich HB at 12:00 on 19/01/2027, against a separate
   search over the same trips in Polars (a direct trip or one change of 120 s, no walking):

| To | Arrives | Took (from 12:00) | Vehicles | Separate search |
| --- | --- | ---: | ---: | --- |
| Bern | 12:58 | 58 min | 1 | 12:58, same |
| Basel SBB | 13:16 | 76 min | 1 | 13:16, same |
| Chur | 13:22 | 82 min | 1 | 13:22, same |
| Lugano | 14:28 | 148 min | 1 | 14:28, same |
| Interlaken Ost | 13:59 | 119 min | 2 | 13:59, same |

"Took" includes the wait for the first train. Run again with `tools/validate_journeys.py`.

## What the validation found

* **A foot arrival can beat an earlier vehicle arrival.** The first design kept one label per
  station. A walking arrival 30 s after a vehicle one is better to board from when the change time is
  120 s, and the single label lost it. The reference search showed it; the engine has two labels now,
  with a test that builds exactly that case.
* **Feed transfers are not closed under chaining**, so walks must be allowed to chain.
* **1,715 trips are frequency templates**, not scheduled runs: cable cars (1,538), funiculars (173)
  and ferries (4), with headways of 60 to 3,600 s. With one run each, a lift that runs every minute
  looked like one trip a day. They are now expanded (150,106 extra runs on the date).

## First look at the numbers

Not the dataset (that is Objective 3), only a check that the output is sensible. Median over six
departures from 12:00 to 12:25, places reached within 30, 60 and 90 minutes:

| Origin | 30 min | 60 min | 90 min |
| --- | ---: | ---: | ---: |
| Zürich HB | 673 | 3,090 | 6,551 |
| Bern | 434 | 1,717 | 3,907 |
| Basel SBB | 328 | 1,070 | 3,216 |
| Chur | 162 | 540 | 1,338 |
| Interlaken Ost | 44 | 210 | 725 |
| Andermatt | 13 | 48 | 130 |
| The median station | 13 | 98 | 453 |

Zürich HB is the top station and the Zürich rail stations follow. 4,259 stations (12%) reach no other
place within 60 minutes of a noon departure, including the wait.

## Limits

See "Not modelled" in the ADR. Two matter for reading the numbers: every change is 120 s, and a
through service that changes its trip number at a station counts as a change.
