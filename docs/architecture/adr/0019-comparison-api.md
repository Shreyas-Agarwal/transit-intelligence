# ADR 0019: An API for Comparing Timetables

## Status

Accepted, amended by [ADR 0020](0020-static-published-dataset.md) and [ADR 0023](0023-city-list-and-city-view.md)

## Date

2026-12-13

## Related

* [ADR 0012](0012-browser-local-self-service-analytics-studio.md): static analytics in the browser.
* [ADR 0013](0013-adopt-polyglot-domain-driven-monorepo-architecture.md): left the API language open.
* [ADR 0015](0015-transit-network-representation-and-silver-data-contract.md): the Silver contract it reads.
* [ADR 0018](0018-web-application-and-map-context.md): the site that calls it.

## Context

The network page gains a comparison of two days: which lines were added, removed or changed. One
published timetable is about 40 MB in Silver, with some four million stop times, and several
publications are kept. Sending that to each visitor is wasteful, and live data will need a server
anyway.

## Decision

### 1. A FastAPI service in `domains/api`

The work is a query over Parquet, so the language of the data code matters more than the speed of
the web framework. Dependencies: `fastapi`, `uvicorn`, `polars`; for tests and checks `httpx2`,
`pytest`, `pyright` and `ruff`. Adding to this list needs the operator's consent.

It reads Silver static files of one contract version and writes nothing. It imports nothing from
the ingestion domain.

This amends ADR 0012 for comparisons only. The network view still runs in the browser.

### 2. A comparison is of two service days

Each side is a date, read from the newest publication that covers it unless one is named.

### 3. Trips are compared by content

A trip is its stations in order and its departure times. `trip_id` is not used: between
publications it matched so badly that almost no trip came out unchanged. A change of platform
within a station is therefore not a change.

### 4. A line is a mode, a number and an operator

Operator ids are reissued at timetable changes. A line with no match under its own id is paired
with one of the same mode and number if they share at least half of the smaller one's stations.

A line's **regular route** is the stations and links that at least a tenth of its trips that day
use. Without that floor, one depot run marked a line as rerouted.

A line is **added**, **removed**, **route changed** (different regular route), **times changed**
(same regular route, different trips) or **unchanged**. The map draws regular routes only.

### 5. A day is a day of one city

Added in Sprint 07. `/api/compare` and `/api/vehicles` take a `city`, a city id of
[ADR 0023](0023-city-list-and-city-view.md), and answer for the trips of the journey patterns that
call at one of its inside stations, whole, so a trip keeps the calls it makes outside the city.
`city` has no default. `/api/cities` lists the cities and the timetables each has a view of.

The API reads contract 4: `trip_times` and `pattern_stops`, never the national `stop_times`, and
the inside stations from the city's view (`nodes.parquet`). It does not build a view; for a
timetable with none it answers 503 and names the command. It still imports nothing from the
ingestion domain.

The API also serves a city's map files, the ones `export_web` writes, at
`/api/cities/<city>/files/<name>`, and lists the cities that have them. A named list of files
is served and nothing else. `/api/network` counts the trips on each link of a city on one date,
from the journey patterns, so the Network page can show a day and not only the typical weekday. The live site reads every page's data this way, for every city that has
been exported, and offers every date the timetables cover. Only the published site
([ADR 0020](0020-static-published-dataset.md)) is limited to a chosen set; how that deploys with
several cities is not decided (the five cities' run files alone are 47 MB for seven dates).

### 6. The site reaches it under `/api`

The same origin as the pages, through the dev server's proxy locally.

## Consequences

* The site is no longer static alone: the comparison needs a running process.
* How both are hosted is not decided.
* The TypeScript types repeat the API's schema by hand.
* A single extra trip marks a line as times changed; the counts show how much moved.
* A part served by about a tenth of a line's trips can cross the floor and read as a route change.
* Stops served only occasionally are not drawn; the details count the trips that leave the route.
* A line renumbered between two days shows as one removed and one added.

## Alternatives considered

* **Compare in the browser.** No server, but each visitor downloads and joins two timetables.
* **Precompute every pair of days.** No server either, but the pairs grow with the square of the dates.
* **Axum (Rust).** Lean and good for streams, but the data code would be written again.
* **Fastify (TypeScript).** Shares a language with the site, not with the data.
