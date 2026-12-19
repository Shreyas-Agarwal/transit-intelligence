# ADR 0024: Routing Engine for Reachability

## Status

Accepted. Builds on [ADR 0022](0022-journey-patterns.md).

## Date

19/12/2026

## Related

* [Sprint 08](../../roadmap/phase-2/sprint-08/sprint-spec.md), Objective 2.
* [The routing engine](../../research/routing-engine.md): the spike, the validation, the run times.
* [Places](../../research/places.md): what a destination is.

## Context

Sprint 08 asks how many places a person can reach from every station, within 30, 60 and 90 minutes,
at different times and on different days. That needs the earliest arrival at every other station
from a given start and time: following connections in time, which the network graph does not carry.
The question is asked for 34,735 origins, several departures each, 18 times of day and day types,
and again for each mode removed and each closure, so one search must be cheap.

## Decision

### 1. A Rust crate does the search, Python prepares its input

The crate `access` in the ingestion Rust workspace uses only crates the workspace already has
(`parquet`, `arrow-*`, `clap`, `serde_json`) and threads from `std`. Python does the joins
(`access_bundle.py`) and writes flat tables for one service date; Rust loads them and does nothing
but search. Pure Polars cannot do the search: it is millions of small dependent steps. `numpy` would
be a new dependency and would still loop in Python.

### 2. One folder per date

`data/silver/<source_id>/access/<snapshot>/timetable/<date>/` holds `stations`, `routes`, `trips`,
`transfers` and `meta.json`. Times are seconds from 00:00 of the date. The date's timetable is its
own trips; plus the tail of the previous date's trips that run past midnight, shifted by -24 h; plus
the next date's trips that leave before 06:00, shifted by +24 h, so an evening search can ride them.
A trip with a `frequencies` entry is expanded into its runs (cable cars, funiculars, a few ferries).

### 3. RAPTOR over station patterns

A route is a station pattern and a mode. A route is split wherever one trip would overtake another,
because the search relies on trips of a route leaving in order. The search runs in rounds, one per
vehicle boarded, up to 6 (five changes), and does not look past 90 minutes after the start by default.

Each station has two labels, the earliest arrival by vehicle and the earliest on foot, because a
later walking arrival can be worth more than an earlier vehicle one: changing between vehicles
needs 120 s (`change_s`), a walk needs none. Walks chain, because feed transfers are not closed under
chaining. A search can be limited to a set of modes, which is how a mode is removed.

Each label keeps its parent pointer per round, so a journey can be rebuilt leg by leg.

### 4. What is measured

T(v,u,t) is the earliest arrival at any station of place u, less t: it includes waiting at the
origin, riding, waiting at changes and walking on feed transfers. R(v,t,τ) counts the places other
than v's own whose T is at most τ. A change at one station is 120 s, whatever the station.

### 5. Validated against an independent search

The engine is tested against a label-setting search over the original trips, which knows nothing of
routes, splitting or rounds, on random timetables with overtaking, repeated stations and chained
walks: every earliest arrival is equal, and every journey rebuilds into valid legs. On the real
feed, five journeys are compared with a separate search in Polars.

## Not modelled

* **First and last mile.** Only stations are origins and destinations, and walking is only the feed's
  transfers.
* **Station-specific change times.** Every change is 120 s, and platform-to-platform times within a
  station are not in the feed's transfers.
* **Staying on board.** A through service that changes its trip number at a station (`block_id`) is
  a change of 120 s here, which makes it a little slower than it is.
* **Inexact frequencies.** A frequency template is expanded at its headway as if exact.
* **Real time.** Everything is the timetable.
* **Journeys of more than 90 minutes, or 5 changes,** unless a caller asks for them.

## Consequences

* The national weekday run (34,735 origins, 6 departures) takes 28 s on 16 threads at 290 MB; the
  spec's worry about core-days was unfounded.
* The engine is a library: closures, mode removal and what-ifs (Objectives 7 to 9) are parameters
  and input changes, not new searches.
* A second implementation of the search exists, in the tests, to be kept in step with the engine.
* The Rust workspace gains a crate that is not a downloader; it reads Silver, which the other crates
  do not.
