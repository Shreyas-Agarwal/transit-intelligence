# Sprint 06 Retrospective

## What We Planned

Four stages: edge geometry, the map, the scheduled-vehicle animation and real-time ingestion, in
that order. Geometry and the map were committed, the animation was a stretch, and real-time was
expected to move to the next sprint.

## What Actually Happened

The first three were delivered and real-time was not started. A timetable comparer, not in the
plan, was built between the map and the animation, and brought the project its first backend.

---

## Most Important Discovery

**A correct answer to the wrong question looks like a bug.** The comparer's first results were
accurate to the data and still misleading:

* One depot run out of 384 trips was enough to mark a tram as rerouted, and to draw a branch it
  does not normally serve.
* Colouring track rather than lines showed a removed tram in the "changed" colour, because other
  trams still used its rails.
* Two dates a day apart differed widely because they were different weekdays, which the page did
  not say.
* The city's trams had run on what appears to be a temporary works timetable all year, so the
  return to normal looked like a mass rerouting.

What fixed them was asking what a rider would call a change: a regular route, one colour per line,
and a note of which days and which publication are being compared.

---

## What Went Well

* **Checking claims against the trips.** Counting the trips behind a drawn line separated real
  reroutes from depot runs.
* **Looking at the page.** Screenshots of the real data showed problems that passing tests did
  not: a map that was almost all one colour, and station names floating with no line under them.
* **One rule, reused.** The line matching and the regular-route share built for the comparer
  applied to the animation as they were.
* **No new frontend dependency.** The vehicles are drawn on a plain canvas.

## What Could Be Tightened

* **The faults were found by use, not by review.** The misleading colours, the over-reported
  reroutes and month-first dates all reached the operator before being caught.
* **A claim made from the map was wrong.** Tram 4 was reported as losing a branch that only one
  depot run had used.
* **An ADR was written for something that was not a decision** (how the animation works) and was
  removed before it was pushed.
* **PR #32 merged while checks were still running** and with its ADR still Proposed. The checks
  passed afterwards.
* **The sprint again ran ahead of its dates.** The planned windows no longer describe when the
  work happens.

---

## Lessons Learned

* Test a summary against cases a person knows, such as one tram line, before trusting its totals.
* A map draws everything with equal weight, so rare trips must be filtered before they are drawn.
* Say on screen what is being compared.

---

## Follow-Up Actions

* Plan the next sprint around real-time, beginning with tests and a live check of the `realtime`
  crate.
* Decide `feat/ingestion-v3` before live data is stored, and the Zurich boundary.
* Decide where the site and the API are hosted.
* Add a test of animated positions over a real-data excerpt to `make ci`.

---

## Final Assessment

The network can now be seen, compared and watched. The goal the sprint was named for, the
timetable beside what really happens, is still ahead, and it depends on the one part of the system
that has never been verified.
