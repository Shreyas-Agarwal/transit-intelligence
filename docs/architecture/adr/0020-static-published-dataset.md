# ADR 0020: A Static Published Data Set for the Public Site

## Status

Accepted

## Date

13/12/2026

## Related

* [ADR 0012](0012-browser-local-self-service-analytics-studio.md): static analytics in the browser.
* [ADR 0018](0018-web-application-and-map-context.md): the site, already built as static files.
* [ADR 0019](0019-comparison-api.md): the API, which this amends for the public site.

## Context

The public site is to run at `transit.agarwal.systems` on the Vercel Hobby plan, which offers no
persistent server. Silver exists only on the operator's machine, so a build on Vercel has nothing to
generate data from. The comparison and the animation both call `/api`.

ADR 0019 rejected precomputing because the pairs grow with the square of the dates. That holds for
every pair, not for a chosen few. For Zurich, one day of vehicles is 5.6 to 7.6 MB (0.7 to 0.9 MB
gzipped) and one comparison is 0.20 to 0.24 MB (about 0.05 MB gzipped).

The Hobby plan limits a static upload to 100 MB, counted uncompressed. Whether that is per file or
per deployment is unconfirmed, so this decision assumes per deployment.

## Decision

### 1. The public site reads files, local development keeps the API

The web app chooses between the two in one place, at build time. Both return the same types.

### 2. A published file is the API's response, unchanged

An export command in `domains/api` asks the API itself and writes each body as received. No
comparison or vehicle logic is written a second time.

For a re-run to give identical files, **the API orders trips by `trip_id`**. Today the order of
`/api/vehicles` differs from one process to the next.

### 3. What is published is a committed list

A configuration file names the dates and the comparison pairs. A date is read from the newest
publication that covers it, as in ADR 0019. A side of a pair may name a publication instead, which
is how two publications of the same day are compared.

An index lists what was published, with each file's size and hash and a format number. The site
offers only what the index lists.

### 4. At most 70 MB of data, shipped with the deployment

The export fails above that. The data is not committed. The site is built where Silver is and
deployed prebuilt.

## Consequences

* A visitor can pick only the published dates and pairs.
* Publishing new data means a new deployment from the operator's machine.
* A date that no downloaded publication covers cannot be published.
* Each city adds its own files, so from Phase 2 the dates are chosen per city.
* When the budget is reached, a compact vehicle format is the planned way out: it measured at about
  half the size uncompressed. It needs a decoder in the web app and a new format number.
* The live phase needs a server again, and `/api` stays for it.

## Alternatives considered

* **A small API host.** Render's free service stops when idle and has no disk, the AWS free plan
  expires, and Fly or a VPS costs money and needs running.
* **DuckDB WASM over Parquet in the browser.** No server and any date, but the queries would be
  written again and the web app reworked.
* **Every date and every pair.** One year of vehicle files alone is over 2 GB.
