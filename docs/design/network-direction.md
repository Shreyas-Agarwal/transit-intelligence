# Direction on the network map

The graph keeps the two directions of a link as separate edges (ADR 0015), so a link can have
different trips each way, or run one way only. In the Zürich view 464 of 4,808 edges have no reverse
edge, and 308 of the 3,848 busy pairs differ by more than 25% between their directions. The map
draws one line per station pair and mode, weighted by the busier direction, and only the hover
gives each direction's trips (Sprint 07, Objective 6).

## Decision

Arrows along the line, where the direction tells something:

* A link that runs one way only, or whose busier direction has more than 1.25 times the trips of
  the other, carries arrowheads pointing the busier way.
* A link whose directions are about equal carries none, so that most of a dense network stays as
  clean as it is now.
* The arrows show from zoom 11, where a link is long enough to hold one. The lines and their
  weights do not change.
* The hover keeps giving both directions' trips per hour. It and the arrows use the same rule, the
  `direction` of `lines` in `src/lib/map/weights.ts`.

The legend says what an arrow means. The arrow is ink, not a colour, so it does not depend on
telling colours apart.

## Alternatives considered

* **Two lanes, one per direction.** Shows both rates at once, but doubles the lines and the lane
  offsets of "colour by mode" already use that room.
* **A direction filter** (outbound or inbound). There is no outbound for a link between two
  stations, only a bearing, so it would need a reference point.
* **Arrows on every link.** They would cover a map where most directions are balanced.
