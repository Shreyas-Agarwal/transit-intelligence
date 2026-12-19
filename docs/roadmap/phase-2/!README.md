# Phase 2 Sprints

Phase 2 runs the whole Swiss network through the pipeline and lets the user choose a city as a view of it. The plan, the decisions behind it and the exit criteria are in the [December 2026 rebaseline](../rebaseline-2026-12.md#phase-2-switzerland).

| Sprint | Dates | Main Target / Theme | Status |
| :--- | :--- | :--- | :--- |
| **Sprint 07** | 14/12/2026 – 03/01/2027 | One national network, Zurich as its first view | Done 19/12/2026 ([closure report](sprint-07/closure-report.md)) |
| **Sprint 08** | 21/12/2026 – 10/01/2027 | Reachability and temporal connectivity of the national network | [Planned](sprint-08/sprint-spec.md) |
| **Sprint 09** | not set | Population-weighted accessibility, terrain and land-use features, expected accessibility | [Draft](sprint-09/sprint-spec.md) |
| **Sprint 10** | not set | Operator mapping, Zürich's connection to the country, national analytics, the deploy decision | Not yet specified |

Sprint numbers continue from Phase 1.

## What Phase 2 still has to do after Sprint 08

Measured against the [rebaseline's exit criteria](../rebaseline-2026-12.md#phase-2-switzerland). Sprint 08 was not in that plan; it answers the "national analytics meaningful" and "intercity connections" criteria with reachability,.

| Exit criterion | State after Sprint 07 | Left to do |
| --- | --- | --- |
| Canonical model takes the national dataset | Met | none |
| Volume within 3 GB | Met | repeat for the new timetable year (Sprint 08, Objective 1) |
| No duplicate stations or connections | Met (checks fail on duplicates) | places (Sprint 08) are a second grouping, not a replacement |
| Transport modes handled consistently | Met in the graph (counts per mode) | mode shares per municipality (Sprint 08, Objective 6) |
| Intercity and regional connections | Edges by mode exist | reachability (Sprint 08) |
| Operators, agencies and networks told apart | **Not met** | hand-maintained mapping under version control (moved, Sprint 10) |
| National analytics meaningful | **Partly**: sampled betweenness exists, no national analysis page | reachability (Sprint 08); national betweenness published with its sampling stated; a cut search that does not scale quadratically (moved, Sprint 10) |
| How Zürich connects to the country | **Not met** | gateways, trips crossing the city boundary by mode, smallest separating set (moved, Sprint 10) |

Also carried from Sprint 07:

* **Deployment of the public site.** Seven cities and seven dates come to about 140 MB against the 70 MB limit of ADR 0020. Needs a decision: fewer dates, a compact vehicle format, or fewer cities.
* **Earlier publications on contract 4.** Eight snapshots at about 350 MB of Silver each, for the comparisons that were dropped from `published.config.json`.
* **The country's delay sweep**, and a look in a browser at the arrows, the country map and city switching on the Delays page.
* **Amending the Sprint 07 spec's out-of-scope list** to match what was built.
* **Phase 2 closure:** a phase report against the exit criteria, and the decision on where real time, passenger pressure, perturbation and simulation are placed (rebaseline open question 1). The Show HN launch waits for this, and for outputs a reader can act on; the Access maps are the first candidate.

Sprint 09 is now a [draft](sprint-09/sprint-spec.md) built on the Sprint 08 results: population-weighted accessibility, terrain and land-use features, and expected accessibility. The content once planned for it (operator mapping, Zürich's connection to the country, national analytics, and the deploy decision) moves to Sprint 10, which has no spec yet. Phase 3 (Europe) starts after these.
