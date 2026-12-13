# Network Resilience and the Analysis Page

Which closures leave stations with no way through, what a closure does to journeys, and how `/analysis`
shows both. Findings from the data are in [research](../research/network-weak-points.md).

Centrality says which stations are important. This says which failures hurt, which is a different
list.

---

## Where each figure is worked out

```mermaid
graph LR
    Graph[(Silver graph<br/>nodes, edges, weights,<br/>transfers)] --> Export[export_web<br/>resilience.py]
    Export --> Files[(nodes, edges, weights,<br/>walks, contexts, cuts<br/>Parquet)]
    Files --> Duck[DuckDB WASM<br/>queries.ts]
    Duck --> Page[/analysis]
    Duck --> Worker[web worker<br/>closure.ts, graph.ts]
    Worker --> Page
```

| Figure | Worked out | By |
| --- | --- | --- |
| Single points of failure, only links across, what each cuts off | At export, for every context | `resilience.py` |
| Effect of a closure the visitor chooses on journeys | In the browser | `closure.ts` |
| Shuttle suggestions and the order to reopen | In the browser | `closure.ts` |

A **context** is one day type (Mon–Fri, Saturday, Sunday), one time band (all day or one of the five
in [ADR 0015](../architecture/adr/0015-transit-network-representation-and-silver-data-contract.md))
and one walking limit. That is 54 contexts, few enough to precompute. Closures the visitor chooses are
not: any set of stations and links can be closed.

---

## The graph

* **A link** is an unordered pair of stations. It runs in a context when the pair averages at least one
  trip a day, in either direction.
* **A walk** joins two stations in every context: the feed's transfers always, and straight lines up to
  the walking limit (0, 250 or 400 m). `walk_s` is the feed's minimum transfer time where it has one,
  else 1.3 times the distance at 1.2 m/s. A walk only joins stations that something rides to.
* **Closing a station** removes its links. A train that passes it without stopping is a different link
  and stays open.
* Only the **largest connected part** is judged. What no longer reaches the largest remainder after a
  closure is **cut off**.

Averages run over the whole service calendar of the snapshot, so a context describes a typical day of
that day type, not one date.

## Weak points (`resilience.py`)

For each context:

* Station candidates are the articulation points of rides and walks together. A closure is kept when it
  cuts off at least one station inside the region.
* A link is a candidate when each end is a dead end or an articulation point. A pair that can also be
  walked is never the only way across.
* `departures_cut` is the trips a day leaving the stations cut off, not counting the closed one.

The export writes `contexts.parquet` (counts per context), `cuts.parquet` (one row per closure that
cuts something off) and `walks.parquet`. Nothing in the module knows the region: the caller passes the
set of stations inside it, which Phase 2's city views need.

## Closures (`closure.ts`)

Journey time is riding and walking between stations. Waiting and changing are not counted, so the
damage is understated. Every station inside the region weighs the same, because the feed has no
passenger demand.

* **Impact:** journeys from every inside station to every other, open against closed: the share that
  can no longer be made, the share more than a minute slower, the mean extra time of those, the
  stations cut off and the places that lose most.
* **Shuttles:** candidate pairs are stations up to 1.5 km apart around the damage. The 30 that
  reconnect most are scored, and the three best shown, by stations reconnected, then journeys restored,
  then time saved. A shuttle takes 1.3 times the straight distance at 5 m/s, after 5 minutes' wait.
* **Reopening order:** each closed item is reopened alone and ranked by the journeys and time it gives
  back.

Shuttles and reopening are scored from a sample of 200 origins to keep the page responsive, so their
figures can differ a little from the impact figures.

---

## The page

`/analysis` has a rail of controls and figures, and a map. Weekday, time band and walking limit apply
to both tabs.

| Tab | Shows |
| --- | --- |
| **Weak points** | Three shares (stations that are single points of failure, links that are the only way across, departures behind those stations); a ranked list of stations or links with what each cuts off; a scatter of centrality against stations cut off; the count by time band. |
| **Closure** | Close stations by name or by clicking stations and links; the effect on journeys; shuttles to add and remove; which to reopen first. |

`/analysis?view=closure` opens the second tab.

Status is never shown by colour alone: a single point of failure is a diamond, a closed place a crossed
square, a cut-off station a ring on a dashed line, a shuttle a double line. The footer states the
model's assumptions and the snapshot date.

| Part | Where |
| --- | --- |
| Page | `domains/web/src/routes/analysis/` |
| Graph, simulator, queries, worker | `domains/web/src/lib/analysis/` |
| Map layer | `domains/web/src/lib/map/ImpactLayer.ts` |
| Scatter and band bars | `domains/web/src/lib/components/` |

## Tests

`domains/ingestion/transform/tests/fixtures/cuts.json` is a small network read by both
`test_resilience.py` and `closure.test.ts`, so the two agree on what a closure cuts off.

## Limits

* No disruptions, passengers or capacity: a closure removes links and nothing else.
* Walks are straight lines, so a river or a rail yard between two stops is not seen.
* The region is a box (ADR 0015, open decision 1), and stations outside it appear in what is cut off.
