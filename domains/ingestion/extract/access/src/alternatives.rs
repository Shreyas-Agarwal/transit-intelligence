//! How much of a station's reach hangs on the one link most of its trips use.
//!
//! The link is closed for that station's own search only: every trip that runs over it, in either
//! direction and of any mode, is gone, as in a closure.

use std::collections::BTreeMap;

use crate::raptor::{Params, Scratch, query, reach_by_place};
use crate::timetable::Timetable;

const DAY: i32 = 86_400;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Busiest {
    /// The station at the other end.
    pub to: u32,
    /// Trips over the link on the date, both ways.
    pub trips: u32,
    /// Trips that call at the station on the date.
    pub trips_all: u32,
    /// The routes that run over the link.
    pub routes: Vec<u32>,
}

/// The link of `station` with the most trips on the date (the lower neighbour on a tie), or `None`
/// if nothing runs there.
#[must_use]
pub fn busiest_link(tt: &Timetable, station: u32) -> Option<Busiest> {
    let mut routes: Vec<u32> = tt
        .routes_at(station as usize)
        .iter()
        .map(|&(r, _)| r)
        .collect();
    routes.dedup();
    let mut links: BTreeMap<u32, (u32, Vec<u32>)> = BTreeMap::new();
    let mut trips_all = 0;
    for r in routes {
        let route = &tt.routes[r as usize];
        // The folder also holds the ends of the day before and after.
        let trips = (0..route.n_trips)
            .filter(|&t| (0..DAY).contains(&route.dep_at(t, 0)))
            .count() as u32;
        trips_all += trips;
        let mut ends: Vec<u32> = route
            .stops
            .windows(2)
            .filter(|w| w[0] != w[1])
            .filter_map(|w| match (w[0] == station, w[1] == station) {
                (true, _) => Some(w[1]),
                (_, true) => Some(w[0]),
                _ => None,
            })
            .collect();
        ends.sort_unstable();
        ends.dedup();
        for to in ends {
            let link = links.entry(to).or_default();
            link.0 += trips;
            link.1.push(r);
        }
    }
    let (to, (trips, routes)) = links
        .into_iter()
        .max_by_key(|(to, (trips, _))| (*trips, std::cmp::Reverse(*to)))?;
    Some(Busiest {
        to,
        trips,
        trips_all,
        routes,
    })
}

/// Places within `tau` of `origin` at each departure: `(with every link, without the link)`.
#[must_use]
pub fn without_link(
    tt: &Timetable,
    scratch: &mut Scratch,
    origin: u32,
    link: &Busiest,
    departures: &[i32],
    params: Params,
    tau: i32,
) -> (Vec<u32>, Vec<u32>) {
    let mut best = Vec::new();
    let mut reach = |scratch: &mut Scratch| -> Vec<u32> {
        departures
            .iter()
            .map(|&depart| {
                query(tt, scratch, origin, depart, params);
                reach_by_place(tt, scratch, origin, depart, &[tau], &mut best)[0]
            })
            .collect()
    };
    let with = reach(scratch);
    scratch.close(&link.routes, true);
    let without = reach(scratch);
    scratch.close(&link.routes, false);
    (with, without)
}

/// The median, the mean of the middle two when there is an even number.
#[must_use]
pub fn median(values: &[u32]) -> f64 {
    let mut v = values.to_vec();
    v.sort_unstable();
    let mid = v.len() / 2;
    match v.len() {
        0 => 0.0,
        n if n % 2 == 1 => f64::from(v[mid]),
        _ => f64::midpoint(f64::from(v[mid - 1]), f64::from(v[mid])),
    }
}
