# ADR 0016: Silver Reliability Model

## Status

Accepted

## Date

2026-12-13

## Related

* [ADR 0015](0015-transit-network-representation-and-silver-data-contract.md). This ADR replaces its
  section 3 ("strict on structure, tolerant on content") and extends sections 2 and 4.
* [ADR 0014](0014-local-first-durable-state-gtfs-static-downloader.md): the Bronze layout.

## Context

A tolerant ingestion system is not automatically a trustworthy analytical one. A feed can be 99.9%
valid and still produce a wrong graph if the other 0.1% holds a hub station. Silver must keep as
much valid information as it can and say how far that information can be relied on.

Contract version 2 falls short of that:

* One ratio (0.1% per table) covers every parse error, whichever field it hits.
* A broken core reference rejects the whole snapshot. A stop with bad coordinates is removed, and
  rows that point at it are left dangling without a report.
* Quarantining a `stop_times` row joined its neighbours, so a trip A → B → C with a bad B produced
  an A → C link that does not exist.
* A source column named like a derived one (`mode`, `station_id`, `arrival_secs`) is trusted as if
  the pipeline had computed it.
* A rejected snapshot persists no diagnostics. Accepted ones hold free-text warnings.
* Outputs record the contract version, but not the source feed version or the code that ran.

The 20261210 and 20260801 nationwide snapshots showed **no defects** (keys, references,
coordinates, names, stop times, calendar coverage). The thresholds below are therefore policy, not
fitted to observed noise, and strict values cost nothing on today's feed.

## Decision

### 1. Absolute invariants

These are not configurable. No threshold relaxes them.

**Every published Silver snapshot guarantees:**

| Id | Guarantee |
| --- | --- |
| G1 | Source identifiers are kept verbatim |
| G2 | Each entity table has a unique, non-blank primary key |
| G3 | Derived keys are collision-free |
| G4 | Every reference is either resolved or carries an explicit non-resolved state |
| G5 | No invented adjacency: an edge comes only from two rows consecutive in the source trip |
| G6 | Canonical transformations read contract columns only |
| G7 | Every excluded, nulled or altered record is counted in diagnostics |
| G8 | A snapshot is fully written before it is visible, and records its four versions (section 6) |

**The snapshot is rejected, at any count, when:**

* a required table or required column is missing, or a required table is empty;
* `stop_id`, `route_id` or `trip_id` has duplicates whose rows differ;
* two natural keys collide on one derived key;
* a required table is outside its row-count sanity range.

Byte-identical duplicate rows are not ambiguous. They are de-duplicated and counted.

### 2. Invalid entities and unresolved relationships

| Case | Example | Disposition |
| --- | --- | --- |
| **Invalid entity**: it cannot be identified | blank `stop_id` | Quarantine the row |
| **Unusable attribute**: identity is fine | unparseable latitude | Keep, null the value, set a state |
| **Unresolved relationship** | `trips.route_id` matches no route | Keep the row, set a state |
| **Broken sequence or set**: a missing member changes the meaning | bad `stop_sequence` | Isolate the whole unit |

* Reference columns get a companion `<column>_state`: `resolved`, `missing` (blank) or
  `unresolved` (no such parent). An entity is only quarantined when it has no identifier, so a
  reference can never point at a quarantined one by name.
* Stops get `location_state` (`ok`, `missing`, `invalid`). Coordinates outside the WGS84 range are
  `invalid`.
* For a required value, blank and unparseable have the same disposition. Diagnostics tell them
  apart (`missing`, `invalid`).
* The unit of isolation is the thing whose meaning the defect corrupts. A trip with an unusable or
  conflicting `stop_sequence` keeps its rows, is marked `sequence_state = broken` and contributes
  no edges. A service with an unusable `calendar_dates` row is marked `calendar_state =
  incomplete`, because a lost "removed" exception would make it run on a day it does not.

### 3. Tolerances are per table and field

A tolerable defect is isolated or marked as above. Above its **reject limit** the whole snapshot is
rejected and `latest` stays where it was. Ratios are over the rows of the table, except where noted.

| Table and field | Defect | Reject above |
| --- | --- | --- |
| `stops.stop_id`, `routes.route_id`, `trips.trip_id` | blank | 0.01% |
| `stop_times.trip_id` | blank or unresolved | 0.01% |
| `stop_times.stop_id` | blank or unresolved | 0.1% |
| `stop_times.stop_sequence` | unusable or conflicting | 0.1% **of trips** |
| `trips.route_id` | blank or unresolved | 0.1% |
| `trips.service_id` | no calendar entry | 1% |
| `stops.stop_lat`, `stops.stop_lon` | missing or invalid | 0.5% |
| `stops.stop_name` | blank | 1% |
| `stop_times.arrival_time`, `departure_time` | unparseable | 0.5% |
| `calendar`, `calendar_dates` | unusable row | 0.1% **of services** |
| `frequencies` | unusable row | 0.1% |
| `transfers`, `frequencies` references | unresolved | no limit; marked and reported |

A feed with neither `calendar` nor `calendar_dates` is reported as an error and makes journey
planning `unsuitable`; the limit on `trips.service_id` applies when a calendar table exists.

**One set of predicates.** The step that counts a defect is the step that acts on it, so validation
and transformation cannot disagree. Every row-preserving table satisfies
`rows_bronze = rows_conformed + rows_quarantined + rows_deduplicated`, checked on each run and
recorded in the manifest. Counts cover every affected row, never only the sampled ones. Regional
tables, stations, edges and weights are derivations and carry no such rule.

Nationwide ratios decide rejection only. Whether the region's data is usable is decided by section
7, which looks at what the defects touch rather than how many there are.

### 4. Unknown columns

Unknown columns are preserved with their original values and types and listed in diagnostics.
Canonical stages select contract columns by name and ignore the rest. A source column whose name
the pipeline reserves (`station_id`, `stop_key`, `mode`, `arrival_secs`, `*_state`, and so on) is
preserved as `src_<name>`.

### 5. Identity

| Identity | What it is | Stable across snapshots |
| --- | --- | --- |
| **Source** | `stop_id`, `trip_id`, `route_id`, `didok`: the publisher's strings | Not promised |
| **Domain** | `station_key`, `line_key`, `edge_key`: our idea of a real-world thing | Intended |
| **Snapshot** | `snapshot_id`: one Bronze publication | Never reused |

* A row is globally identified by `(snapshot_id, source id)`.
* `stop_key` is a compact form of the source `stop_id`, not a domain identity. Trips and platforms
  have no domain identity yet.
* Stations record `station_id_basis` (`didok`, `parent_station`, `stop_id`), so a consumer can tell
  a stable identity from a fallback.

**Key encoding.** A derived key hashes its kind and each part as a null marker, or a presence
marker, a byte length and the bytes. No two different part lists encode alike.

**A deterministic hash is not a durable identity.** It follows the natural key, so a corrected
DIDOK number or two merged stations would silently change `station_key`. Policy:

* A station's domain id is the natural key under which we first knew it.
* A later renumbering or merge is recorded as an alias, `external id -> canonical id`, with a
  reason and the first snapshot it applies to, in `identity_aliases.csv` under version control.
  Aliases are applied before keys are derived and are part of the configuration hash.
* Aliases are added by a person. The pipeline does not guess that two stations are the same.
* Each snapshot writes `identity_map.parquet` (`snapshot_id`, `entity_type`, `external_scheme`,
  `external_id`, `canonical_id`, `internal_key`), so identity history is queryable.

A split of one station into two has no alias form and needs a new decision when it first happens.

**Domain vocabulary.** GTFS is an input format, not our permanent language. These stay separate
concepts, even while Silver columns still use GTFS names:

| GTFS-shaped today | Domain concept |
| --- | --- |
| `stop_id` | Source stop identity |
| `station_id`, `station_key` | Canonical station identity |
| `trip_id` | Scheduled service journey identity |
| `route_id` | Source route identity |
| `line_key` | Line identity |
| `service_days` | Service availability |
| `stop_times` | Scheduled stop event |
| `edges` | Scheduled network connectivity |

Contract 3 does not rename tables. Adding a non-GTFS source is the point at which to do it, in its
own ADR.

**Geography and network are different dimensions.** `stop_type` is replaced by two columns:

* `geographic_scope`: `inside`, `outside` or `unknown` (no usable location), from coordinates only.
* `network_relation`, from trips only. A *regional trip* calls at an inside stop. `internal` is an
  inside stop such a trip calls at, `boundary` any other stop it calls at, `external` a stop no
  regional trip calls at.

A station is a network node when it is inside the region or a regional trip calls at it.

### 6. Diagnostics and reproducibility

Each run writes `data/silver/diagnostics/<snapshot_id>/`, for rejected snapshots too:

* `checks.parquet`: one row per check with `check_id`, `severity` (`info`, `warning`, `error`,
  `fatal`), `table`, `field`, `disposition`, `affected_count`, `total_count`, `ratio`,
  `reject_limit`.
* `records.parquet`: provenance for affected records (`check_id`, source file, source keys,
  original value), capped per check. The check row keeps the full count.
* `manifest.json`: `snapshot_id`, `source_feed_version` (`feed_info.feed_version`, null if absent),
  `contract_version` (now `3`), `transform_version` (bumped whenever output can change, plus the
  git commit when available), a hash of the input files and a hash of the configuration (boundary
  and limits).

The same inputs, versions and configuration produce the same data.

### 7. Suitability by use

Accepting a snapshot does not say it fits every purpose. `suitability.json` gives each use a status
(`suitable`, `degraded`, `unsuitable`) with the check ids behind it.

| Use | Depends on | Unsuitable when |
| --- | --- | --- |
| Network construction | stop locations, stop references, sequences | a hub is affected, or > 0.1% of region trips are broken |
| Journey planning | the above, calendar, times, transfers | any region service has an incomplete calendar |
| Reliability analysis | times, trip and line identity, calendar | > 0.5% of region stop events lack a time |
| Cascading failure simulation | complete topology and transfers | any hub or bridge station is affected |
| Real-time propagation | `trip_id` and `stop_id` resolution, times | > 0.1% of region stop events are unresolved |

`degraded` means a relevant defect exists below those limits. A **hub** is one of the 50 busiest
stations in the region by daily trips. A **bridge** station is one whose removal disconnects the
network. A hub or bridge is **affected** when its location is unusable, or more than 0.1% of its
stop events belong to a broken trip. Missing times do not count here: they do not change topology,
and they are judged under reliability analysis.

The last three uses have no consumer yet, so their rules are provisional. Suitability covers
defects the pipeline can detect. It cannot tell that the publisher left out a trip.

The graph builder is the one existing consumer: it does not publish a graph when network
construction is `unsuitable`.

## Consequences

* Contract version `3`. Silver gains state columns, a diagnostics root and `suitability.json`.
  Version 2 consumers must check the version.
* Loading becomes more lenient for broken core references (marked, not rejected) and stricter for
  critical identifiers and sequences.
* Broken-sequence and reference checks add passes over `stop_times`. The 3 GB memory budget has to
  be re-verified.
* Suitability rules need tests with defects injected into hub and non-hub stations.
* The headway column is renamed `implied_average_headway_min`. It is band length over trips per
  day, not the interval between departures: thirty trips in the first hour of a three-hour band
  read the same as thirty spread evenly. Routing needs departure intervals computed from
  `stop_times`.
* Known limitation: a stop that loses its coordinates cannot be known to be inside the region. If
  no regional trip reaches it through another inside stop, it leaves the regional network, is not
  counted as a hub, and shows up only as `degraded`. The reject limit on coordinates bounds how many
  stops this can happen to, not which.
* Known limitation: a `stop_times` row with a blank `trip_id` cannot be attributed to a trip, so
  its trip cannot be marked broken and may join the neighbouring stops. Only the 0.01% reject limit
  bounds this.
* Known limitation, unchanged by this ADR: `edge_weights` groups by the **service day's** weekday
  and wraps times past 24:00 into `night`. "Friday night" therefore mixes early Friday with the
  hours after Friday midnight, which fall on Saturday's clock.

## Alternatives considered

* **One snapshot-wide ratio.** Hides a concentrated failure in a critical field.
* **Reject on any defect.** Trustworthy, but one bad row in 50 million blocks every update.
* **Suitability as one quality score.** A number does not say which use it affects.
