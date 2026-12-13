# Between Phase 1 and Phase 2: Network Analysis and Delay Cascades

**Status:** Delivered on 13/12/2026, ahead of Sprint 07. It was not part of the
[rebaseline](rebaseline-2026-12.md) sprint plan and has no sprint number.

**Why here:** both run on the scheduled Zurich network that Phase 1 built, and need no new data,
service or dependency.

---

## Delivered

| Piece | What it does | PR | Design | Findings |
| --- | --- | --- | --- | --- |
| Network analysis | Single points of failure, closures, shuttles, reopening order | #42 | [network resilience](../design/network-resilience.md) | [weak points](../research/network-weak-points.md) |
| Delay cascades | Hold a trip and follow the delay; where and when it hurts most | #43 | [delay cascades](../design/delay-cascade.md) | [experiments](../research/delay-cascade-experiments.md) |

Both have a page on the site, `/analysis` and `/delays`, that works as static files: heavy tables are
made at export time and the interactive simulation runs in a web worker. The network page's side rail
was also redesigned (#41).

## Changes from the earlier plan

| Change | Detail |
| --- | --- |
| Cascades did not wait for the national network | The rebaseline expected them to need the whole network. A first version runs on Zurich alone. |
| Missed transfers | Not modelled. Delays spread by queues, platforms and vehicle blocks. |

## Verification

On 13/12/2026, `make ci` passes in `domains/ingestion` (191 Python and 21 Rust tests), `domains/web`
(110 tests) and `domains/api` (31 tests). The static build passes `check-deploy` at 91.1 MB.

## Carried forward

* Both pages describe the timetable year that ended on 12/12/2026.
* The delay engine exists in Python and TypeScript; a rule change touches both.
* Passenger data, and checking cascades against observed delays.
* In Phase 2 both must take a city view: `resilience.py` already does not know the region, the cascade
  export reads the Zurich subset.
