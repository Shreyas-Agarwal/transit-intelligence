# Transit Semantic Model v1

Sprint 05, Objective 2. The documented entities, keys and relationships of the Silver
layer (contract version 3 — see [ADR 0015](../architecture/adr/0015-transit-network-representation-and-silver-data-contract.md)
and [ADR 0016](../architecture/adr/0016-silver-reliability-model.md), which also maps these GTFS names to domain concepts).
Natural GTFS ids are never replaced; derived `*_key` columns sit beside them.

## Entities and keys

| Entity | Silver artifact | Primary key | Derived key | Notes |
| --- | --- | --- | --- | --- |
| Agency | `agencies` | `agency_id` | — | 21 in the zone |
| Route | `routes` | `route_id` | `line_key` (agency, short name, type) | `mode` = family of `route_type` |
| Trip | `trips` | `trip_id` | — | `route_id` → Route, `service_id` → Service |
| Stop Time | `stop_times` | (`trip_id`, `stop_sequence`) | — | times are Int32 seconds from service-day start |
| Stop (platform) | `stops` | `stop_id` | `stop_key` | `geographic_scope`, `network_relation` |
| Station | `stations` | `station_id` (= `didok`) | `station_key` | roll-up of platforms |
| Service | `calendar`, `calendar_dates`, `service_days` | `service_id` | — | `service_days` = one row per (service, date) it runs |
| Edge | graph `edges` | (`source_station_id`, `target_station_id`, `mode`) | `edge_key` | directed |

## Relationships

```text
Agency 1─* Route 1─* Trip 1─* StopTime *─1 Stop *─1 Station
                      │
                      *─1 Service 1─* ServiceDay (date)
Station *─* Station   via Edge (per mode) and via TransferEdge (walking)
Route   *─1 Line      via line_key (a line outlives a timetable year)
```

## Relationships that don't resolve

References are never a reason to drop a row. Each carries `<column>_state`
(`resolved` / `missing` / `unresolved`), and too many in a critical field reject the snapshot.
See [ADR 0016](../architecture/adr/0016-silver-reliability-model.md) for limits.

## Identity rules

1. A **stop** is identified by `stop_id`; GTFS-RT refers to exactly this.
2. A **station** is `coalesce(didok, parent_station, stop_id)`, unless an alias maps that to an
   earlier id. `station_id_basis` says which was used.
3. A **line** is `line_key`, stable across timetable years; a `route_id` is not.
4. An **edge** is a station pair per mode; its `edge_key` is a pure function of those three.

## Network semantics

A **node** is a station inside the region or on a regional trip. An **edge** is "at least one scheduled trip goes
directly from station A to station B without an intervening stop". Edge weight = average
trips per day, by ISO weekday and time band (`night`, `am_peak`, `midday`, `pm_peak`,
`evening`, by the source departure hour), over the feed's service calendar.
