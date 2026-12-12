# Sprint 05 Retrospective

## What We Planned

Sprint 05 was Sprint 04 run again, unchanged in substance: profile the Zurich subset, document a semantic model, decide the network representation, build the graph pipeline, compute baseline analytics. The carryover notice set a bar — if this sprint also failed to deliver, that would no longer be a one-off.

## What Actually Happened

It delivered all five. The work started from a graph v1 that had never survived the real feed (its only run was killed for lack of memory) and became a verification-and-hardening sprint: housekeeping, fitting the pipeline into 3 GB, profiling the real data, a typed and tolerant Silver contract, a station-level weighted network, analytics, and a timetable-comparison tool. The Silver layer was treated as the foundation real-time ingestion will join onto, which raised the bar from "a graph exists" to "the contract is solid".

---

## Most Important Discovery

**Testing on data that fits is not testing.** Every test passed on 2-million-row fixtures; the first run on the real feed (49.8 M rows) needed over 9 GB and took the editor down. The design had a hidden assumption — "the data fits in memory" — that nothing had ever forced anyone to state. Everything after that was easier once the real feed, not the fixture, became the standard of truth: a 56 KB excerpt of the real feed now sits in the test suite, and the full feed is run under a hard memory cap before a change is called done.

The second discovery was the same lesson in another form: profiling the real data *changed the design*. Extended route types, times past 24:00, `didok` making the station roll-up exact, route ids that embed the year — none of that was visible from the code.

---

## What Went Well

* **Verifying on the real feed, under a cap.** Running every experiment under `systemd-run -p MemoryMax=3G` meant a failure killed one process, not the desktop, and made "fits in 3 GB" a measured fact. Time was nearly free in exchange (≈10 s one-shot vs 13 s bucketed for the edge build).
* **Equivalence tests found real bugs.** The bucketed-versus-one-pass test exposed a merge bug (exploding route lists multiplied trip counts), and the bucketed weights test exercised the calendar maths. Memory-optimising working code is mostly rewriting it, so proof the output didn't change was the safest asset.
* **A wrong-looking result was investigated, not reported.** "80% of trips rerouted" in the timetable comparison turned out to be platform ids being reassigned; comparing by station gave 21% rerouted and 59% platform-only. "Four disconnected components" turned out to be rail vs tram/bus, joined by walking transfers. Both changed what the tools report.
* **Tolerance was designed in, not bolted on** — quarantine with a threshold, counted warnings, structure strict and content tolerant — because the realtime stage will depend on it.
* **Scope followed the real goal.** The decision to make the branch the full pipeline with the right contract, rather than another v1, avoided leaving "lots of pieces left".

## What Could Be Tightened

* **One large commit.** The first pass bundled the contract, graph, calendar, validation and comparison into a single commit, which is hard to review. It was split into logical commits before pushing; reviewable commits should be the default, not a correction.
* **Profiling came last.** Objective 1 was the first objective on the list and the last one written, yet its findings drove the design. It should have been run first, against the real feed.
* **The spec and the build diverged quietly in one place.** Betweenness is listed as excluded in the spec and was built anyway. It is documented as an extra here and in the ADR, but a spec that is overruled should be amended at the time.
* **ADR numbers collided again.** 0014 was claimed twice (once by the downloader ADR, once by the sprint spec). It was caught by housekeeping, but "check the next free number before reserving it" remains a habit worth having.
* **An attribution trailer slipped into an early PR and commit** against the project's preference; the preference is now recorded as a standing instruction.
* **Defaults were chosen where decisions were open.** The Zurich boundary is a box because something had to be; it is a default, not a decision, and is flagged as such in ADR 0015. Defaults that look like decisions are how drift starts.

---

## Lessons Learned

* The standard of truth is the real data at real scale. Fixtures that fit comfortably prove logic, not viability.
* When two numbers disagree with intuition, find out why before reporting either; both surprises here were correct answers to a question the tool hadn't asked properly.
* A foundation layer earns its keep by what it tolerates and reports, not just what it accepts.

---

## Follow-Up Actions

* Accept (or amend) ADR 0015; decide the geographic boundary.
* Merge PR #27 (housekeeping) and the network-modeling PR; then update the Phase 1 roadmap table: Sprint 05 Completed, Sprint 06 Planned.
* Re-transform the stale `gtfs_fp2026_20260819` Silver output with the current contract before anyone compares against it.
* Start Sprint 06 (`sprint-06/sprint-spec.md`).
* Keep the practice: real-feed verification under a memory cap before declaring a data change done.

---

## Final Assessment

Sprint 05 did what Sprint 04 could not: it delivered all five objectives, and it left the Silver layer in a state realtime can build on. The honest caveats — an ADR still Proposed, a default boundary, and nothing yet proven against live data — are recorded where the next sprint will find them.
