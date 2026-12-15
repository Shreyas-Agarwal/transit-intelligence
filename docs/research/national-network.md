# The national network

Snapshot `gtfs_fp2026_20261210`, contract 4. The network is built for the whole country, with no region cut, by the rules of [ADR 0015](../architecture/adr/0015-transit-network-representation-and-silver-data-contract.md). This is the Objective 3 deliverable of [Sprint 07](../roadmap/phase-2/sprint-07/sprint-spec.md).

## Counts

| | Count |
| --- | ---: |
| Stations (nodes) | 35,699 |
| Edges (station pair and mode) | 90,915 |
| Edge weights (edge, weekday, time band) | 2,214,589 |
| Transfer edges | 7,860 |
| Hops considered | 46,702,971 |
| Hops inside one station (not edges) | 51,686 |
| Self-loop edges | 0 |
| Stations with no edge or transfer | 0 |

Run: 3 min 33 s, 2.71 GB peak under the 3 GB cap.

Edges by mode:

| Mode | Edges | Trip-hops |
| --- | ---: | ---: |
| Bus | 77,808 | 37,564,092 |
| Rail | 9,795 | 2,799,713 |
| Tram | 1,425 | 5,917,183 |
| Ferry | 781 | 7,928 |
| Cable | 692 | 93,326 |
| Other | 185 | 5,678 |
| Funicular | 175 | 93,040 |
| Metro | 54 | 166,453 |

## Checks

`graph.structure_info` runs on every build and raises if any of these fail, so a build that breaks them is never published:

* one node per station;
* one edge per source station, target station and mode, with unique edge keys;
* every edge and transfer ends at a node.

## Connected components

Riding edges plus walking transfers give 26 weak components. The largest holds 35,591 of the 35,699 stations (99.7%). The other 25 hold 108 stations between them. The biggest are 35, 12 and 10 stations, named after places in Germany such as Isny, Böblingen and Schorndorf. These look like cross-border lines whose far end is only partly in the feed. Not checked further.

Riding edges alone give 323 weak components, so walking transfers join about 300 pieces. Tram and bus stops at a rail station are separate stations from the rail station, so transfers are what connect them. There are 117 strong components. The cause was not investigated.

## Hubs

The hubs used by suitability are the 50 stations with the most trips per day (`strength_in + strength_out`). The top ten are city centre bus and tram stops: Genève gare Cornavin, Bern Bahnhof, Genève Bel-Air, Luzern Kantonalbank, Zürich Central. The rail stations come lower: Zürich HB is 20th, Bern 95th, Lausanne 539th, Genève 681st and Basel SBB 691st.

This is a consequence of counting trips. A dense bus or tram stop sees many short trips, and a rail station sees fewer, longer ones. By betweenness the order changes: Zürich HB, Bern Bahnhof, Fribourg Poya, St. Gallen, Winterthur. "Busiest" and "most central" are different questions, so the choice of hub measure matters for the later analytics (Sprint 08). Nothing was changed here.

## Limits

* Betweenness is approximate nationally: 1,000 source pivots, scaled up (recorded in the diagnostics as `betweenness_pivots`). Exact values are only produced per city (Objective 4).
* Rail and bus at one place are different stations unless the feed gives them one `parent_station`, so the rail-to-bus link is a transfer edge.
* The component check says nothing about whether the 108 outlying stations are real islands or cut-off lines.
