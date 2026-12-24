# ADR 0025: Disruption Model for Closures

## Status

Accepted. Builds on [ADR 0024](0024-routing-engine.md).

## Date

25/12/2026

## Related

* [Sprint 08](../../roadmap/phase-2/sprint-08/sprint-spec.md), Objective 8.
* [Corridor closures](../../research/corridor-closures.md): the findings.
* [Network resilience](../../design/network-resilience.md): the cut search for a city, which stays.

## Context

Sprint 08 asks how much of the country's reach hangs on one corridor, one line or one interchange.
The feed holds the timetable. It does not say which tracks a train uses, where it could turn round,
what a dispatcher would do, or how long repairs take. The model has to be honest about that, and
still be a parameter of the engine rather than a new search for each kind of event.

## Decision

### 1. A disruption is cancelled trips and stations without changes

One file, `disruption.json`, lists the cancelled rows of the date's `trips.parquet` and the stations
where no change is possible. Python decides what goes in it (`access_closures.py`); the engine applies
it to the timetable before it searches, and does not know why a trip is gone. Every command that
searches (`run`, `serve`, `journey`, `compare`) takes the same file. It carries the number of trips of
the timetable it was made for, and is refused by another.

### 2. A closed link cancels whole trips

A link is two stations a train calls at one after the other. Every train over a closed link is
cancelled from its first station to its last, in both directions. Short runs, diverted trains and
replacement buses are not modelled. **Every loss is therefore an upper bound.**

### 3. A corridor is the links that mostly serve it

A corridor is named by two stations. A link between them belongs to it if at least 75% of the trains
over it call at both. Without that share, closing Zürich–Winterthur would close Zürich HB–Oerlikon and
with it most of the suburban network; at 50% unrelated suburban lines still go. If a direct train would
survive, the corridor is refused, and the links have to be named. A line with no call on it, such as
the Gotthard base tunnel, is named by its links.

### 4. An interchange that is unavailable can still be used

At such a station nobody can board after a ride, or walk on after one. A journey can still start there,
end there or ride through. It is one station of the feed: the tram stop outside is another.

### 5. What is reported

A journey is one origin station, one of six departures and one destination place, reached within
90 minutes by the earliest journey the search keeps. If a disruption leaves that journey whole, nothing
changes for it. Otherwise it is *lost* (the place is not reached within 90 minutes) or *diverted*
(another journey gets there), with the extra time. R is compared as in the reachability dataset.

## Not modelled

* **Dispatching:** trains that turn short, run round, or wait.
* **Replacement services,** and people walking or driving instead.
* **Capacity:** a diverted journey always finds a seat.
* **Recovery over time.** A closure lasts the whole day; nothing is claimed about restoration.
* **Tracks.** Two lines between the same stations are one link if their trains make the same calls,
  and two lines on the same tracks are separate links if they do not.

## Consequences

* A new closure is a command: `access_closures --between "Bern" "Thun"`, or `--link` for each link.
* Service cuts are the same thing with other trips in the list, so they needed no engine change.
* The engine compares many disruptions against one undisturbed search, and searches again only for
  departures a disruption touches.
* A disruption belongs to one build of one date's timetable. Rebuilding the timetable means running
  the closures again.
