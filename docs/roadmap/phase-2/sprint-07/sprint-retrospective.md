# Sprint 07 Retrospective

## What We Planned

Five objectives that change the foundation under a working product: contract 4 national Silver, journey patterns, a national network, a city list and view, and the API and site on top, with a parity check against `v1.0.0` as the safeguard. Objectives 4 and 5 were stretch. The city selector, other cities and polygon boundaries were out of scope, for Sprint 08.

## What Actually Happened

All five landed in five days, not three weeks, and a sixth was added. The planned scope was exceeded on purpose, at the operator's request: municipality polygons instead of boxes, five more cities and then the whole country, a city selector, and a site that reads everything live from the API, not from a chosen published set. The deployed site was left alone and is now the open question, not a finished one.

---

## Most Important Discovery

**The parity check was the product's best test, and it found a bug in the release it was protecting.** The Zürich view matched `v1.0.0` on stations, edges and trips per day, and differed on 846 edge weights, all between two stations outside the box. They were wrong in `v1.0.0`: its service calendar was built from the subset's trips only, so trips outside it lost their weight while their hops stayed. The published site had been showing them too low since the release. A check written to prove "nothing changed" is worth most when the old side is allowed to be the one that is wrong.

The second discovery was a limit, not a bug: the single-point-of-failure search is quadratic in the stations. It was fine for a city, and a run for the country was stopped after 10 minutes with no end in sight. The country gets its map and not its analysis, and the export now says so, per city, instead of failing.

---

## What Went Well

* **Patterns made the API cheap.** Reading a city's day through `pattern_stops` and `trip_times` takes 1.2 s and 770 MB, and the national link counts for one date take 0.5 s. Neither reads the national `stop_times`.
* **A view, not a copy.** One city view feeds the export, the API and the parity check, so a city is a line in `cities.toml` and a command. Basel and the country took minutes.
* **Every heavy run was capped.** After an uncapped run took the machine down on 15/12, each data run used a 3 GB cgroup, and nothing took the desktop down again. The national export, which never finished, was stopped by hand with no harm.
* **Real data checked the new endpoints.** The API's day for `zurich-v1` was compared with the published `v1.0.0` file trip by trip, and the date-specific link counts with the exported weights, before the pages relied on them. Both turned up an explanation, not a surprise.
* **The operator's questions improved the product.** Direction on the map (a graph of directed edges drawn undirected) and the date on the Network page (a typical weekday only) were not in any spec. Both were found by asking what a person would expect to see, and both became work.

## What Could Be Tightened

* **A scope that grows needs its spec to follow.** The spec still lists the city selector, other cities and a national map as out of scope. They were delivered, and the deviation is in the closure report only. The spec should have been amended when the decision was made, as Sprint 05's retrospective already said.
* **Pages that hold state resist change.** The city selector reloads the page, because each page loads one city's data once and holds a lot of state on top of it. It is simple and it works, but it is a choice made around the pages and not for the user.
* **Visual work was not looked at.** The arrows, the country map and the Delays page for other cities were built to pass type checks and tests and then looked at by the operator, not by the author. Layout and legibility cannot be tested that way.
* **Nothing was said about the published site until the numbers were in.** Five cities came to 103 MB against a 70 MB limit only after the export ran. The budget for N cities should have been worked out when the cities were chosen.
* **Old publications were left behind.** Only the 10/12 snapshot is on contract 4 in Silver, so the three comparisons between older timetables vanished from the published set without a decision to drop them.
* **A long export ran with no sign of life.** The country's analysis printed nothing for ten minutes, and the cause (a quadratic step) was found by reading the code, not by any progress output.

---

## Lessons Learned

* A parity check should be allowed to blame the old side. Write down every difference, then decide whose fault it is.
* When a method has a size limit (here, quadratic in the stations), the limit should be a stated property of the method, and the export should refuse or skip with a reason, not run and be killed.
* An expected feature that is missing from the data is not always a date or a bug. There is no through train from Zürich to Milan in the Swiss feed, and nothing past Feldkirch or Bregenz. The feed ends at the first foreign stations, and the map can only show what the feed holds.
* Tell the operator what was not looked at. A passing test suite says nothing about whether an arrow is readable.

---

## Follow-Up Actions

* Merge the Objective 5 PR. Contract 3 Silver is already deleted; the old top-level `cascade`, `compare` and `diagnostics` folders can follow.
* Decide how the published site deploys with several cities: fewer dates per city, a compact vehicle format (ADR 0020), or only some cities.
* Reprocess the earlier publications onto contract 4 (about 350 MB of Silver each) so the comparisons between publications return.
* Amend the sprint specs so out-of-scope lists match what was built, in the same commit as the decision.
* Sprint 08: national analytics (the cut search needs a different method), how Zürich connects to the rest of the country, and the operator mapping.
* Look at the arrows, the country map and city switching on the Delays page, and tune them.

---

## Final Assessment

Sprint 07 did what it set out to: the site now runs on a national model through a city view, with seven cities and a parity report that shows the old Zürich was slightly wrong and the new one is not. What it leaves open is plain: the deployed site, the older publications, and the national analytics that the current method cannot reach.
