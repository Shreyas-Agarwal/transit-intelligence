# Transit Intelligence Platform — Roadmap

This directory contains the long-term architectural roadmap, sprint structure, and phased evolution strategy for the Transit Intelligence Platform.

The roadmap exists to ensure the platform evolves in a disciplined, computationally coherent manner while avoiding uncontrolled scope expansion, architectural drift, and premature complexity.

This project is not being developed as a conventional SaaS platform or CRUD application.

It is being developed as a long-term computational observability system for studying dynamic transit network behavior, operational instability, cascading failures, recovery dynamics, and multimodal infrastructure interactions using live public transportation data.

---

## Core Development Philosophy

The platform prioritizes:

- Operational observability over feature accumulation
- Replayability over ultra-low-latency streaming
- Architectural clarity over premature scalability
- Temporal consistency over hyper-distributed infrastructure
- Stable abstractions over rapid expansion
- Derived intelligence over premature AI systems
- Progressive systems complexity over uncontrolled ambition

The objective is not to build a perfect simulator immediately.

The objective is to progressively construct a replayable operational observatory capable of analyzing increasingly sophisticated mobility network dynamics.

---

## Architectural Evolution Strategy

The roadmap is intentionally layered.

Each phase introduces one fundamentally new class of complexity while preserving stable architectural foundations established by earlier phases.

The order was rebaselined on 13/12/2026, when Phase 1 closed. The reasons and trade-offs are in the [December 2026 rebaseline](rebaseline-2026-12.md). The platform now evolves in this order:

1. A scheduled network model for one city
2. National scale, with cities as views
3. Portability across feeds and countries
4. Change over time
5. Different data-quality environments
6. Non-GTFS sources and very large networks

Real-time observability, passenger pressure, external perturbation and simulation stay on the roadmap but are not yet placed. Real time returns once the system is mature.

---

## Phase Overview

| Phase      | Focus                                                   | Status                               |
| ---------- | ------------------------------------------------------- | ------------------------------------ |
| Phase 1    | Zürich Operational Observatory                          | Closed 13/12/2026, without real time |
| Phase 2    | Switzerland: national network, cities as views          | Next                                 |
| Phase 3    | European Foundation                                     | Planned                              |
| Phase 4    | Historical Network Intelligence                         | Planned                              |
| Phase 5    | Indian Expansion                                        | Planned                              |
| Phase 6    | Global Stress Tests & Interoperability                  | Planned                              |
| Not placed | Real time, passenger pressure, perturbation, simulation | Deferred                             |

Between Phase 1 and Phase 2, [network analysis and delay cascades](network-analysis-and-delays.md) were delivered on the Zurich network.

The former Phase 1.5 (Zürich canton and ferries) is absorbed into Phase 2, because the national feed includes both. The former Phase 4 (cross-city validation) is replaced by Phases 3 to 6.

---

## Phase 1 — Zürich Operational Observatory

### Status

Closed on 13/12/2026 after six sprints ([Phase 1 sprints](phase-1/!README.md)).

### Delivered

- GTFS static ingestion and a typed, tolerant Silver layer (ADRs 0014 to 0016)
- A weighted station network with edge geometry (ADRs 0015, 0017)
- A web map with a scheduled-vehicle animation (ADR 0018)
- A timetable comparer between two snapshots (ADR 0019)

### Not delivered, moved to Not Placed

- GTFS-RT snapshot ingestion and the Redpanda snapshot ledger
- Snapshot-diff operational state and replay
- Live delay propagation and operational reliability metrics

---

## Phase 2 — Switzerland: National Network, Cities as Views

### Objective

Run the whole Swiss network through the pipeline and let the user choose a city, derived on request from the national network rather than from a separate pipeline run.

### Core Expansion Areas

- National and regional rail
- Trams and buses
- Ferries and boats
- Mountain railways and other specialised services
- Multiple operators, and different service patterns and calendars

### Core Deliverables

- National, region-free Silver (contract version 4) within the 3 GB memory budget
- Journey patterns as canonical Silver; `stop_times` stored partitioned by trip
- A source namespace (`source_id`) in identity and storage paths
- A national station graph and national network analytics
- A version-controlled list of cities and a per-city view of the national network
- A city selector in the web application
- How Zurich connects to the rest of the national network

### Architectural Focus

This phase validates:

- whether the canonical model takes a national dataset
- one network without duplicate stations or connections
- consistent handling of every transport mode
- operators, agencies and networks as separate concepts
- a pipeline that handles the volume within a fixed memory budget

The detailed plan and exit criteria are in the [December 2026 rebaseline](rebaseline-2026-12.md#phase-2-switzerland). Sprints are listed in [Phase 2 sprints](phase-2/!README.md).

---

## Phase 3 — European Foundation

### Objective

Validate the canonical data model against different European GTFS ecosystems.

| # | City / Network | Country | Primary purpose |
| - | --- | --- | --- |
| 1 | Zurich | Switzerland | Existing baseline; validate the current pipeline |
| 2 | Stockholm | Sweden | National aggregation and regional feeds |
| 3 | Amsterdam | Netherlands | Multimodal networks and multiple operators |
| 4 | Brussels | Belgium | Multi-operator feed integration |
| 5 | Oslo | Norway | National-scale datasets and GTFS/NeTEx differences |

### Core Deliverables

- Multi-city ingestion
- Canonical network representation
- Feed provenance and quality metadata
- Consistent network construction
- Cross-city network analytics
- A city-level comparison dashboard

### Exit Criterion

The same transformation and analytical pipeline processes all five networks without city-specific architectural forks.

---

## Phase 4 — Historical Network Intelligence

### Objective

Move from analysing individual network snapshots to understanding how networks evolve.

| # | City / Network | Country | Primary purpose |
| - | --- | --- | --- |
| 6 | Copenhagen | Denmark | Historical schedule and network comparisons |
| 7 | Paris / Île-de-France | France | Large-scale regional network and historical changes |
| 8 | New York | USA | Large metropolitan network, multiple feeds and historical versions |

### Core Deliverables

- Versioned GTFS snapshots
- A feed-to-feed comparison engine, starting from the timetable comparer (ADR 0019)
- Stop and route change detection
- Service frequency changes
- Network topology changes
- Historical network analytics
- Structural evolution and network resilience research

### Exit Criterion

Given two versions of a city's GTFS feed, the platform explains how the network and its scheduled services changed. It separates genuine operational changes from corrections, identifier changes and changes in feed coverage.

---

## Phase 5 — Indian Expansion

### Objective

Validate the platform against a different public-transport ecosystem and data-quality environment.

| # | City / Network | Primary purpose |
| - | --- | --- |
| 9 | Delhi NCR | Bus and metro integration |
| 10 | Chennai | Bus, metro and suburban railway |
| 11 | Bengaluru | Bus-heavy network and metro integration |
| 12 | Mumbai | Multiple operators and complex multimodal integration |
| 13 | Kolkata | Metro and suburban railway; local data-quality challenges |

These are candidate networks, not five confirmed official GTFS feeds of equal quality. Availability, licensing, coverage and provenance are verified before each one is onboarded.

### Core Deliverables

- Indian GTFS ingestion
- Multi-operator integration
- Data-quality classification
- Source provenance and licensing
- Handling of incomplete or indicative timetable information
- Cross-country analytical comparisons

### Exit Criterion

The canonical model takes Indian transport networks without assuming European conventions or silently accepting lower-quality data.

---

## Phase 6 — Global Stress Tests & Interoperability

### Objective

Show that the platform handles some of the world's most complex public-transport ecosystems.

| # | City / Network | Country | Primary purpose |
| - | --- | --- | --- |
| 14 | London | UK | Complex multimodal network and converted feed provenance |
| 15 | Tokyo | Japan | Multi-operator integration and non-GTFS interoperability |

New York and Paris are in Phase 4, which also tests them at scale. Tokyo's ecosystem spans GTFS, GTFS-JP and operator-specific APIs; the whole railway network is not assumed to be available as one GTFS feed.

### Core Deliverables

- Large-scale network processing
- Multiple feed integration
- Alternative ingestion adapters
- A GTFS-JP compatibility investigation
- Non-GTFS source integration
- Cross-city and cross-country network intelligence

### Exit Criterion

The platform ingests different transport data representations and maps them into one consistent analytical model.

---

## Not Placed

These remain part of the platform's direction but have no phase yet. They are placed once Phase 2 is done.

### Real-Time Observability

GTFS-RT snapshot ingestion, the Redpanda immutable snapshot ledger, snapshot-diff operational state, replay, live delay propagation and operational reliability metrics, carried from Phase 1. It returns once the system is mature, because it adds standing infrastructure that makes deployment harder.

### Passenger Pressure & Demand Dynamics

#### Objective

Introduce inferred passenger-generated pressure dynamics into the operational transit network.

Rather than simulating individual humans directly, this phase models:

- transfer pressure
- station saturation
- congestion accumulation
- redistribution pressure
- recovery elasticity
- probabilistic passenger flow fields

#### Architectural Significance

This phase transitions the platform from:

- operational observability
  to:
- socio-operational observability.

This is expected to be one of the most conceptually challenging phases of the platform.

#### Core Focus Areas

- Congestion field estimation
- Transfer overload dynamics
- Passenger redistribution modeling
- Pressure propagation analysis
- Recovery degradation metrics
- Station fragility scoring

### External Perturbation Systems

#### Objective

Integrate external mobility and disruption systems capable of injecting pressure into the transit network.

Potential Systems

- Airports
- Flight schedules
- Weather disruptions
- Public event surges
- Regional mobility shocks

#### Architectural Focus

External systems are treated as:

- exogenous pressure injectors
- synchronization disruptors
- congestion amplifiers

Airports become especially important once passenger pressure modeling exists because incoming and outgoing flight schedules can influence downstream transfer pressure and multimodal congestion behavior.

This phase expands the observatory into a broader multimodal mobility intelligence platform.

### Research & Simulation Layer

Delay cascades on the scheduled timetable, at platform level, are the first step towards this layer. A first version runs on the Zurich network ([delivered 13/12/2026](network-analysis-and-delays.md)).

#### Objective

Leverage the operational observability platform to investigate broader systems research questions and emergent transit network behavior.

#### Potential Research Areas

- Cascading failure analysis
- Network fragility scoring
- Recovery optimization
- Resilience quantification
- Delay amplification dynamics
- Comparative transit ecology
- Monte Carlo disruption simulation
- Propagation modeling under uncertainty
- Synchronization sensitivity analysis
- Network stress field evolution

Prediction and simulation are treated as derived intelligence layers built on top of reliable operational observability infrastructure.

---

## Sprint Structure & Governance

Development operates on a biweekly sprint cadence.

Each sprint must produce at least one of:

- a visible operational capability
- stable infrastructure improvement
- meaningful architectural clarification
- observability enhancement
- computational reliability improvement

Each sprint directory contains:

- "sprint-spec.md"
- "retrospective.md"
- implementation artifacts
- architectural diagrams (if applicable)

---

## Sprint Retrospective Philosophy

Every sprint concludes with a lightweight retrospective documenting:

- completed operational capabilities
- changed assumptions
- architectural concerns
- intentionally deferred scope
- dependencies for the next sprint

The purpose is preserving architectural continuity and reducing conceptual drift across long development timelines.

---

## Documentation Structure

```text
docs/
└── roadmap/
    ├── !readme.md
    ├── rebaseline-2026-12.md
    ├── phase-1/
    ├── phase-2/
    ├── phase-3/
    ├── phase-4/
    ├── phase-5/
    └── phase-6/
```

Each phase folder contains:

- sprint plans
- retrospectives
- diagrams
- milestone specs
- supporting planning artifacts

A phase folder is created when its first sprint is planned.

---

## Current Active Development Focus

Phase 1 is closed. Phase 2's [Sprint 07](phase-2/sprint-07/sprint-spec.md) is done and [Sprint 08](phase-2/sprint-08/sprint-spec.md) plans national reachability and temporal connectivity. Work so far focused on:

- rebaselining the plan and the system for national scale ([December 2026 rebaseline](rebaseline-2026-12.md))
- national, region-free Silver within the 3 GB memory budget
- journey patterns as the canonical scheduled-service model
- cities as views of the national network
- source namespacing ahead of multi-feed ingestion

Real-time ingestion is deferred until the system is mature.
