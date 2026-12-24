//! RAPTOR: earliest arrival by rounds, one round per vehicle boarded.
//!
//! Round 0 is walking from the origin; round `k` is the best arrival using `k` vehicles, and the
//! walks that follow its last ride. Each station carries two labels, because they are worth
//! different things:
//!
//! * `veh`: the earliest arrival by a vehicle. Changing to another vehicle needs
//!   [`Params::change_s`] at the station.
//! * `foot`: the earliest arrival on foot (a feed transfer, or the origin itself). A walk has its
//!   own time and needs no extra to board.
//!
//! A later walking arrival can be worth more than an earlier vehicle one, when the change time is
//! longer than the gap, so neither label replaces the other. A station is reached at the earlier
//! of the two. Walks chain: a walk may pass through several stations, because feed transfers are
//! not closed under chaining.

use crate::timetable::{Route, Timetable};

pub const NEVER: i32 = i32::MAX;

#[derive(Debug, Clone, Copy)]
pub struct Params {
    /// Vehicles at most; 6 means up to five changes.
    pub max_rounds: usize,
    /// Nothing later than `depart + horizon_s` is ridden or reached.
    pub horizon_s: i32,
    /// Time to change between two vehicles at one station.
    pub change_s: i32,
    /// Bit `m` set: vehicles of mode `m` may be ridden.
    pub mode_mask: u32,
}

impl Default for Params {
    fn default() -> Self {
        Self {
            max_rounds: 6,
            horizon_s: 5400,
            change_s: 120,
            mode_mask: u32::MAX,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Veh,
    Foot,
}

/// How a label was set: the parent pointer of that label in its round.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Via {
    /// No label in this round.
    None,
    /// The origin at its departure time.
    Origin,
    /// Ridden: trip `trip` of route `route`, boarded at position `board`, left at `pos`.
    Ride {
        route: u32,
        trip: u32,
        board: u32,
        pos: u32,
        arrive: i32,
    },
    /// Walked from station `from`, whose label of kind `kind` stood at `at`.
    Walk {
        from: u32,
        kind: Kind,
        at: i32,
        arrive: i32,
    },
}

impl Via {
    fn arrival(self) -> Option<i32> {
        match self {
            Via::None => None,
            Via::Origin => Some(i32::MIN),
            Via::Ride { arrive, .. } | Via::Walk { arrive, .. } => Some(arrive),
        }
    }
}

/// One step of a journey, rebuilt from the parent pointers.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Leg {
    pub from: u32,
    pub to: u32,
    pub depart: i32,
    pub arrive: i32,
    pub via: Via,
    /// Mode of the vehicle for a ride; `None` for a walk.
    pub mode: Option<u8>,
}

/// Reusable working memory, one per thread; a query clears only what it touched.
#[derive(Debug)]
pub struct Scratch {
    rounds: usize,
    n: usize,
    veh: Vec<i32>,
    foot: Vec<i32>,
    round_veh: Vec<u8>,
    round_foot: Vec<u8>,
    /// `via_*[k * n + s]`: how station `s` got its label of that kind in round `k`, if it did.
    via_veh: Vec<Via>,
    via_foot: Vec<Via>,
    prev_veh: Vec<i32>,
    prev_foot: Vec<i32>,
    marked: Vec<u32>,
    next_marked: Vec<u32>,
    in_next: Vec<bool>,
    route_pos: Vec<u32>,
    route_queue: Vec<u32>,
    touched: Vec<u32>,
    is_touched: Vec<bool>,
    change_s: i32,
    /// Routes that may not be ridden, by [`Scratch::close`]; kept from query to query.
    closed: Vec<bool>,
}

impl Scratch {
    /// Working memory for queries of at most `max_rounds` vehicles.
    #[must_use]
    pub fn new(tt: &Timetable, max_rounds: usize) -> Self {
        let n = tt.n_stations;
        let rows = n * (max_rounds + 1);
        Self {
            rounds: max_rounds,
            n,
            veh: vec![NEVER; n],
            foot: vec![NEVER; n],
            round_veh: vec![0; n],
            round_foot: vec![0; n],
            via_veh: vec![Via::None; rows],
            via_foot: vec![Via::None; rows],
            prev_veh: vec![NEVER; n],
            prev_foot: vec![NEVER; n],
            marked: Vec::new(),
            next_marked: Vec::new(),
            in_next: vec![false; n],
            route_pos: vec![u32::MAX; tt.routes.len()],
            route_queue: Vec::new(),
            touched: Vec::new(),
            is_touched: vec![false; n],
            change_s: 0,
            closed: vec![false; tt.routes.len()],
        }
    }

    /// Closes routes to the queries that follow, or opens them again.
    pub fn close(&mut self, routes: &[u32], closed: bool) {
        for &r in routes {
            self.closed[r as usize] = closed;
        }
    }

    /// Makes room for the routes of another timetable of the same stations.
    pub fn fit(&mut self, tt: &Timetable) {
        assert_eq!(self.n, tt.n_stations, "scratch built for other stations");
        if self.closed.len() < tt.routes.len() {
            self.closed.resize(tt.routes.len(), false);
            self.route_pos.resize(tt.routes.len(), u32::MAX);
        }
    }

    /// Whether the last query, on `tt`, left any label that a disruption may have changed: one set
    /// by a cancelled trip, or one at a station where no change is possible. If not, the same query
    /// on the disrupted timetable has the same answer.
    #[must_use]
    pub fn touches(&self, tt: &Timetable, cancelled: &[bool], no_change: &[bool]) -> bool {
        self.touched.iter().any(|&s| {
            no_change[s as usize]
                || (1..=self.rounds).any(|k| match self.via_veh[k * self.n + s as usize] {
                    Via::Ride { route, trip, .. } => {
                        cancelled[tt.routes[route as usize].ids[trip as usize] as usize]
                    }
                    _ => false,
                })
        })
    }

    fn reset(&mut self) {
        for &s in &self.touched {
            let s = s as usize;
            self.veh[s] = NEVER;
            self.foot[s] = NEVER;
            self.prev_veh[s] = NEVER;
            self.prev_foot[s] = NEVER;
            self.round_veh[s] = 0;
            self.round_foot[s] = 0;
            self.is_touched[s] = false;
            for k in 0..=self.rounds {
                self.via_veh[k * self.n + s] = Via::None;
                self.via_foot[k * self.n + s] = Via::None;
            }
        }
        self.touched.clear();
        self.marked.clear();
        self.next_marked.clear();
    }

    fn touch(&mut self, s: usize) {
        if !self.is_touched[s] {
            self.is_touched[s] = true;
            self.touched.push(s as u32);
        }
    }

    fn mark(&mut self, s: u32) {
        if !self.in_next[s as usize] {
            self.in_next[s as usize] = true;
            self.next_marked.push(s);
        }
    }

    /// Earliest arrival at `station` by any means, or [`NEVER`].
    #[must_use]
    pub fn arrival(&self, station: u32) -> i32 {
        self.veh[station as usize].min(self.foot[station as usize])
    }

    /// Vehicles taken by the earliest arrival at `station` (changes are one fewer).
    #[must_use]
    pub fn vehicles(&self, station: u32) -> u8 {
        let s = station as usize;
        if self.foot[s] <= self.veh[s] {
            self.round_foot[s]
        } else {
            self.round_veh[s]
        }
    }

    /// Stations reached by the last query: `(station, arrival, vehicles)`.
    pub fn reached(&self) -> impl Iterator<Item = (u32, i32, u8)> + '_ {
        self.touched
            .iter()
            .map(|&s| (s, self.arrival(s), self.vehicles(s)))
            .filter(|&(_, a, _)| a != NEVER)
    }

    /// Walks on from the stations in `work`, which hold fresh labels.
    fn walk(&mut self, tt: &Timetable, mut work: Vec<u32>, round: usize, limit: i32) {
        while let Some(s) = work.pop() {
            // After a ride, walking on is part of a change. (A label from round 0, at the start of
            // the journey, was walked on from in round 0.)
            if round > 0 && tt.no_change[s as usize] {
                continue;
            }
            let (x, kind) = if self.foot[s as usize] <= self.veh[s as usize] {
                (self.foot[s as usize], Kind::Foot)
            } else {
                (self.veh[s as usize], Kind::Veh)
            };
            for &(to, secs) in tt.feet_from(s as usize) {
                let t = to as usize;
                let arrive = x + secs;
                // Not worth keeping if an earlier foot arrival exists, or a vehicle arrival
                // that is ready to board as soon.
                if arrive <= limit
                    && arrive < self.foot[t]
                    && arrive < self.veh[t].saturating_add(self.change_s)
                {
                    self.foot[t] = arrive;
                    self.round_foot[t] = round as u8;
                    self.via_foot[round * self.n + t] = Via::Walk {
                        from: s,
                        kind,
                        at: x,
                        arrive,
                    };
                    self.touch(t);
                    self.mark(to);
                    work.push(to);
                }
            }
        }
    }
}

/// Earliest arrival at every station from `origin`, leaving at `depart` (seconds from 00:00 of the
/// service date). Results are in `scratch`.
///
/// # Panics
/// If `scratch` was built for fewer rounds than `params.max_rounds`.
pub fn query(tt: &Timetable, scratch: &mut Scratch, origin: u32, depart: i32, params: Params) {
    assert!(
        params.max_rounds <= scratch.rounds,
        "scratch built for fewer rounds"
    );
    scratch.reset();
    scratch.change_s = params.change_s;
    let limit = depart.saturating_add(params.horizon_s);
    let o = origin as usize;
    scratch.foot[o] = depart;
    scratch.via_foot[o] = Via::Origin;
    scratch.touch(o);
    scratch.mark(origin);
    scratch.walk(tt, vec![origin], 0, limit);
    finish_round(scratch);

    for k in 1..=params.max_rounds {
        if scratch.marked.is_empty() {
            break;
        }
        // The routes that serve a marked station, each from its earliest marked position.
        scratch.route_queue.clear();
        for mi in 0..scratch.marked.len() {
            let s = scratch.marked[mi];
            for &(r, p) in tt.routes_at(s as usize) {
                if (params.mode_mask >> u32::from(tt.routes[r as usize].mode)) & 1 == 0
                    || scratch.closed[r as usize]
                {
                    continue;
                }
                let slot = &mut scratch.route_pos[r as usize];
                if *slot == u32::MAX {
                    scratch.route_queue.push(r);
                    *slot = p;
                } else if p < *slot {
                    *slot = p;
                }
            }
        }
        for qi in 0..scratch.route_queue.len() {
            let r = scratch.route_queue[qi] as usize;
            let start = scratch.route_pos[r] as usize;
            scratch.route_pos[r] = u32::MAX;
            ride(tt, scratch, r, start, k, limit);
        }
        let work = scratch.next_marked.clone();
        scratch.walk(tt, work, k, limit);
        finish_round(scratch);
    }
}

/// The stations improved in this round become the next round's marked stations, and their labels
/// become what the next round boards from.
fn finish_round(scratch: &mut Scratch) {
    scratch.marked.clear();
    for i in 0..scratch.next_marked.len() {
        let s = scratch.next_marked[i] as usize;
        scratch.in_next[s] = false;
        scratch.prev_veh[s] = scratch.veh[s];
        scratch.prev_foot[s] = scratch.foot[s];
        scratch.marked.push(s as u32);
    }
    scratch.next_marked.clear();
}

/// Rides route `r` from position `start`, boarding the earliest catchable trip at each station
/// and recording what the trip reaches.
fn ride(tt: &Timetable, scratch: &mut Scratch, r: usize, start: usize, round: usize, limit: i32) {
    let route = &tt.routes[r];
    let n = route.stops.len();
    let change = scratch.change_s;
    let mut trip: Option<usize> = None;
    let mut board = 0usize;
    for pos in start..n {
        let s = route.stops[pos] as usize;
        if let Some(t) = trip {
            let a = route.arr_at(t, pos);
            // A vehicle arrival no earlier than a foot arrival adds nothing: it can neither
            // board sooner nor walk sooner.
            if a <= limit && a < scratch.veh[s] && a < scratch.foot[s] {
                scratch.veh[s] = a;
                scratch.round_veh[s] = round as u8;
                scratch.via_veh[round * scratch.n + s] = Via::Ride {
                    route: r as u32,
                    trip: t as u32,
                    board: board as u32,
                    pos: pos as u32,
                    arrive: a,
                };
                scratch.touch(s);
                scratch.mark(s as u32);
            }
        }
        // Only the first vehicle may be boarded where no change is possible.
        if round > 1 && tt.no_change[s] {
            continue;
        }
        let ready = scratch.prev_veh[s]
            .saturating_add(change)
            .min(scratch.prev_foot[s]);
        if ready == NEVER || ready > limit {
            continue;
        }
        // Only an earlier trip than the one already on board is worth boarding.
        let upto = trip.unwrap_or(route.n_trips);
        if upto > 0 && ready <= route.dep_at(upto - 1, pos) {
            let first = first_trip_departing_from(route, pos, ready, upto);
            if first < upto {
                trip = Some(first);
                board = pos;
            }
        }
    }
}

/// The first of the trips `0..upto` that leaves position `pos` at or after `ready`
/// (trips are ordered, so the departures at one position never decrease).
fn first_trip_departing_from(route: &Route, pos: usize, ready: i32, upto: usize) -> usize {
    let (mut lo, mut hi) = (0, upto);
    while lo < hi {
        let mid = usize::midpoint(lo, hi);
        if route.dep_at(mid, pos) < ready {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    lo
}

/// The destination places reached by the last query within `limit` seconds of `depart`, not
/// counting the origin's own place: `(place, seconds taken)`, in place order.
#[must_use]
pub fn places_within(
    tt: &Timetable,
    scratch: &Scratch,
    origin: u32,
    depart: i32,
    limit: i32,
    best_per_place: &mut Vec<i32>,
) -> Vec<(u32, i32)> {
    best_per_place.clear();
    best_per_place.resize(tt.n_places, NEVER);
    for (s, a, _) in scratch.reached() {
        let p = tt.place_of[s as usize] as usize;
        if a < best_per_place[p] {
            best_per_place[p] = a;
        }
    }
    let own = tt.place_of[origin as usize] as usize;
    best_per_place
        .iter()
        .enumerate()
        .filter(|&(p, &a)| a != NEVER && p != own && tt.place_dest[p] && a - depart <= limit)
        .map(|(p, &a)| (p as u32, a - depart))
        .collect()
}

/// Places reached within each of `taus` seconds of `depart`, not counting the origin's own place.
/// `taus` ascending.
#[must_use]
pub fn reach_by_place(
    tt: &Timetable,
    scratch: &Scratch,
    origin: u32,
    depart: i32,
    taus: &[i32],
    best_per_place: &mut Vec<i32>,
) -> Vec<u32> {
    let limit = taus.last().copied().unwrap_or(0);
    let mut counts = vec![0u32; taus.len()];
    for (_, took) in places_within(tt, scratch, origin, depart, limit, best_per_place) {
        for (i, &tau) in taus.iter().enumerate() {
            if took <= tau {
                counts[i] += 1;
            }
        }
    }
    counts
}

/// The journey to `target` found by the last query, from the origin, one leg per ride or walk.
/// `None` if `target` was not reached.
#[must_use]
pub fn journey(tt: &Timetable, scratch: &Scratch, origin: u32, target: u32) -> Option<Vec<Leg>> {
    let t = target as usize;
    if scratch.arrival(target) == NEVER {
        return None;
    }
    let mut kind = if scratch.foot[t] <= scratch.veh[t] {
        Kind::Foot
    } else {
        Kind::Veh
    };
    let mut round = usize::from(if kind == Kind::Foot {
        scratch.round_foot[t]
    } else {
        scratch.round_veh[t]
    });
    let mut station = target;
    let mut legs = Vec::new();
    for _ in 0..10_000 {
        let via = match kind {
            Kind::Foot => scratch.via_foot[round * scratch.n + station as usize],
            Kind::Veh => scratch.via_veh[round * scratch.n + station as usize],
        };
        match via {
            Via::None => return None,
            Via::Origin => {
                legs.reverse();
                return (station == origin).then_some(legs);
            }
            Via::Ride {
                route,
                trip,
                board,
                arrive,
                ..
            } => {
                let r = &tt.routes[route as usize];
                let from = r.stops[board as usize];
                let depart = r.dep_at(trip as usize, board as usize);
                legs.push(Leg {
                    from,
                    to: station,
                    depart,
                    arrive,
                    via,
                    mode: Some(r.mode),
                });
                // The label the vehicle was boarded from: a foot label that is ready by the
                // departure, or a vehicle label that is, with the change time.
                let (k, boarded) = boarded_from(scratch, from, round, depart)?;
                station = from;
                kind = boarded;
                round = k;
            }
            Via::Walk {
                from,
                kind: from_kind,
                at,
                arrive,
            } => {
                legs.push(Leg {
                    from,
                    to: station,
                    depart: at,
                    arrive,
                    via,
                    mode: None,
                });
                station = from;
                kind = from_kind;
            }
        }
    }
    None
}

/// The label of `station`, from a round before `round`, that a vehicle leaving at `depart` was
/// boarded from.
fn boarded_from(
    scratch: &Scratch,
    station: u32,
    round: usize,
    depart: i32,
) -> Option<(usize, Kind)> {
    for kind in [Kind::Foot, Kind::Veh] {
        for k in (0..round).rev() {
            let via = match kind {
                Kind::Foot => scratch.via_foot[k * scratch.n + station as usize],
                Kind::Veh => scratch.via_veh[k * scratch.n + station as usize],
            };
            let Some(at) = via.arrival() else { continue };
            let ready = match kind {
                Kind::Foot => at,
                Kind::Veh => at.saturating_add(scratch.change_s),
            };
            if ready <= depart {
                return Some((k, kind));
            }
            // An older label of this kind is later, so none can be ready sooner.
            break;
        }
    }
    None
}
