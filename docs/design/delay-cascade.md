# Delay Cascades and the Delays Page

One trip is held at one stop on the scheduled timetable; who else runs late because of it? This is not
a real disruption and not a forecast. Findings are in
[research](../research/delay-cascade-experiments.md); how to run the sweeps is in the
[transform README](../../domains/ingestion/transform/README.md#delay-cascades).

---

## Rules

A delay reaches another vehicle in three ways only:

| Way | Rule |
| --- | --- |
| **Queue** | Vehicles on the same stretch between two stops keep their order. Tram, train and funicular cannot pass whatever the line; a bus only keeps its place within its own line. |
| **Platform** | A platform holds as many vehicles as the timetable itself ever puts there at once, so a late vehicle can keep the next one waiting outside. |
| **Block** | Where the feed says one vehicle runs two trips, the second cannot start before the first has arrived. |

A late vehicle runs between stops in the scheduled time and wins back time only where the timetable has
it standing longer than the minimum. While it is away, others use the platforms. With no delay injected
nothing waits, so the timetable is its own baseline and only what a delay touches is simulated.

Queues and platforms apply inside the region only.

### Assumptions

The feed does not give these. They can be changed per sweep.

| Assumption | Default |
| --- | ---: |
| Shortest time a vehicle keeps a platform | 30 s |
| Clearance before the next can pull in | 30 s |
| Shortest stop | 30 s |
| Shortest layover between two trips of a block | 120 s |
| Closest one vehicle follows another | 60 s |

Not modelled: track layout, junctions, signalling, passenger demand, missed transfers and dispatching.

---

## One model, two implementations

```mermaid
graph LR
    Silver[(Silver<br/>stop_times, trips,<br/>service_days)] --> Sweep[cascade_sweep.py<br/>cascade_experiments.py]
    Sweep --> Results[(data/silver/cascade)]
    Silver --> Export[export_web<br/>cascade_export.py]
    Results --> Export
    Export --> Files[(delay_calls, delay_trips,<br/>delay_stations, delay.json)]
    Files --> Page[/delays]
    Files --> Worker[web worker<br/>cascade.ts]
    Worker --> Page
```

The Python engine (`cascade.py`) runs the experiments, hundreds of thousands of holds. The browser runs
one hold at a time with `cascade.ts`, a port of the same rules, so that a visitor can hold any
departure without a server.

The cost is two copies of the rules. `tests/fixtures/cascade.json` is read by both
`test_cascade_fixture.py` and `cascade.test.ts`: **a change to the rules changes both engines and the
fixture in one commit.**

The port also records which vehicle caused each wait, from which the page tells how far down the chain
a delay is. A trip keeps the level of the delay it already carries unless waiting for another vehicle
is the larger part of its lateness.

## What the export writes

The day is that of the latest experiments for the snapshot, so the profiles and the live simulation
agree. Without experiments, `export_web` writes no delay files and `check-deploy` refuses the build.

| File | Contents |
| --- | --- |
| `delay_calls.parquet` | Every call of the day: trip, station, platform, lane, arrival, departure |
| `delay_trips.parquet` | Line, mode, headsign and the next trip of the same vehicle |
| `delay_stations.parquet` | Name, position and whether inside the region |
| `delay.json` | The date, the assumptions and the profiles |

## Experiments (`cascade_experiments.py`)

Every trip is held at every stop it leaves inside the region, for each hour from 06:00 to 22:00, for 3,
5 and 8 minutes, and at 07:00 and 11:00 also for 10, 15, 20 and 30. The same cases are read four ways:
by hour, by position along the trip, by length of delay, and by place (where delays do the most from
against where the lateness lands). A station needs ten cases to be ranked.

Lateness under a minute is not counted: the timetable is kept in minutes.

---

## The page

`/delays` has a rail of controls and figures beside a map or charts.

| Tab | Shows |
| --- | --- |
| **Try it** | Pick a line and direction, a stop and a departure (or click a station), and a delay of 3 to 30 minutes. Totals, the trips held up grouped by level with the reason, the map, and a timeline that can be played or scrubbed. |
| **Profiles** | For 07:00, 11:00, 17:00 and 20:00: maps of where delays start and where they land; a ranked list; charts by length of delay, position along the trip and hour. |

`/delays?view=profiles` opens the second tab. The tab opens on line 9 held at Paradeplatz, a case that
holds up many others.

| Level | Meaning | Line |
| --- | --- | --- |
| Primary | The held vehicle's own later trip | Ink |
| Secondary | Held up by the held trip | Solid |
| Tertiary | Held up by a secondary delay | Dashed |
| Further on | Held up by a tertiary delay or later | Dotted |

Each level has its own line style as well as its colour, so the map reads without colour.

| Part | Where |
| --- | --- |
| Page | `domains/web/src/routes/delays/` |
| Engine, summaries, departures, worker | `domains/web/src/lib/delays/` |
| Map layer and profile maps | `domains/web/src/lib/map/DelayLayer.ts`, `lib/components/ProfileMap.svelte` |
