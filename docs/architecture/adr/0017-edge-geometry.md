# ADR 0017: Edge Geometry

## Status

Proposed

## Date

2026-12-13

## Related

* [ADR 0015](0015-transit-network-representation-and-silver-data-contract.md): the station graph this draws.
* [ADR 0012](0012-browser-local-self-service-analytics-studio.md): the browser reads Parquet, no backend.
* [ADR 0016](0016-silver-reliability-model.md): tolerate and count, never drop silently.

## Context

The map (Stage 5) and the vehicle animation (Stage 6) need a line for every edge. The feed has no
`shapes.txt`, so any path that follows roads or rails has to come from another source, such as
OpenStreetMap: a new data source with its own licence, matching step and tooling. That work (v2) is
deferred. Consumers must not need to change when it arrives.

## Decision

### 1. A separate artifact

The graph snapshot gains `edge_geometry.parquet`, one row per row of `edges.parquet`:

| Column | Type | Meaning |
| --- | --- | --- |
| `edge_key` | `Int64` | Joins to `edges.parquet` |
| `geometry_source` | `String` | What drew the line: `straight_line` in v1 |
| `coordinates` | `List(List(Float64))` | WGS84 `[lon, lat]` points, source to target |
| `length_m` | `Float64` | Great-circle length along `coordinates` |

`edges.parquet` stays a description of topology, so geometry can be replaced without touching it.

### 2. What consumers can rely on

* Exactly one row per edge.
* `coordinates`, when present, has at least two points, starts at the source station's node
  position and ends at the target station's. Consecutive edges of a trip therefore meet.
* Points are `[lon, lat]`, the GeoJSON order.
* An edge with an unlocated end has null `geometry_source`, `coordinates` and `length_m`. It is
  counted as `edges_without_geometry` in the graph diagnostics.
* Consumers do not branch on `geometry_source`; it is provenance.

### 3. The seam for v2

`build_edge_geometry` takes an optional `GeometrySource`, which returns lines for whichever edges
it can draw. Every other edge gets the straight line, so partial coverage is usable. A line that
breaks the rules above, or an edge given two lines, also falls back and is counted as
`rejected_edge_shapes`. A map-matched path that begins beside the station must be extended to the
station position by its source.

Adding a source needs its own ADR (the data, its licence, its dependencies) and, because the output
changes, a new transform version. Its input files and settings must enter the manifest's hashes, so
that runs stay reproducible.

### 4. Versions

The artifact is additive: no existing column or file changes meaning, so the contract version stays
`3`. The transform version becomes `3.1.0`.

## Consequences

* Straight lines misstate the path and its length, most on long non-stop hops: edges to stations
  such as Hamburg-Altona or Praha are hundreds of kilometres long. The map stage must decide how to
  clip or show them.
* A → B and B → A are separate edges whose lines coincide. The map stage must offset or combine them.
* `length_m` equals `edges.distance_m` for a straight line and will exceed it for a routed one.
  Anything moving along a line uses `length_m`.
* Lines use station positions, so a platform far from its station does not affect them.
* Transfer edges have no geometry: they can be drawn from node positions if a consumer needs them.
* The browser export format (GeoJSON or the Parquet as is) is decided with the map library in Stage 5.

## Alternatives considered

* **A geometry column on `edges.parquet`.** Couples every geometry change to the topology table and
  makes analytics read coordinates they do not use.
* **Draw lines in the front end from node positions.** No artifact now, but v2 would then change
  every consumer.
* **WKB or GeoParquet.** Standard for GIS tools, but the browser would need a decoder or the DuckDB
  spatial extension. Nested lists need neither.
