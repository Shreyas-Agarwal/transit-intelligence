# ADR 0022: Journey Patterns as Canonical Silver

## Status

Accepted. Builds on [ADR 0021](0021-region-free-national-silver.md); amends
[ADR 0015](0015-transit-network-representation-and-silver-data-contract.md).

## Date

15/12/2026

## Related

* [Roadmap rebaseline, December 2026](../../roadmap/rebaseline-2026-12.md): decision 2.
* [Sprint 07](../../roadmap/phase-2/sprint-07/sprint-spec.md), Objective 2.

## Context

A trip is a list of stop events. The national feed has about 3 M trips and 50 M events, but
only about 100,000 distinct ordered lists of platforms: most trips repeat a pattern. A city's trips,
a path through platforms for a simulation, and the unit of change between two timetables all want the
pattern, not the event.

## Decision

### 1. Three tables beside `stop_times`

| Table | Grain | Columns |
| --- | --- | --- |
| `patterns` | one per pattern | `pattern_key`, `n_stops`, `n_trips` |
| `pattern_stops` | one per pattern and position | `pattern_key`, `position` (from 0), `stop_id` |
| `trip_times/bucket=NN.parquet` | one per trip | `trip_id`, `pattern_key`, `arrival_secs` and `departure_secs` as lists aligned to the pattern |

The grain is the platform (`stop_id`). A station pattern is derived from it.

`trip_times` uses the same 32 trip buckets as `stop_times` (ADR 0021), and is written in the same
pass.

### 2. `stop_times` stays

It remains the event table. The real-time join on `(trip_id, stop_sequence)` and invariant G5 (no
invented adjacency) are unchanged. Patterns drop `stop_sequence`: a pattern holds positions, and a
trip's events are in stop order.

### 3. Which trips get a pattern

Those `partitions.ordered_trips` accepts, the same rows the graph reads: a trip with an unusable
`stop_sequence`, or one sequence number naming two stops, gets no pattern and is counted in
`contract.json` (`patterns.trips_without_pattern`). A repeated `(trip_id, stop_sequence)` keeps its
first row. A trip with a null stop id gets no pattern.

### 4. Pattern identity

`pattern_key = stable_key(source_id, "pattern", stop_ids joined by NUL)`: 53 bits, the same for the
same list within one snapshot, a collision refused with `KeyCollisionError`. It is **not** an identity
across snapshots, because platform ids are reassigned between feeds. Comparing patterns across
snapshots is left to Phase 4.

### 5. Exact reconstruction is checked

`verify_patterns` rebuilds every trip's ordered stops and times from `pattern_stops` and
`trip_times` and compares them with `stop_times`, one bucket at a time. It runs in the tests on
fixtures and on the national feed after a run.

## Consequences

* A city's trips are a lookup on `pattern_stops`, not a scan of 50 M events.
* Silver grows by `trip_times`, about the size of the times in `stop_times`, without the repeated ids.
* Times stay per trip. Two trips on one pattern share stops, never times.
