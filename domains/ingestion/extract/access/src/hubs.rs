//! How an origin gets to a few chosen places: the typical travel time and the changes it takes.
//!
//! Reachability counts places; this asks about particular ones (the ten largest, say). An origin
//! is searched at every departure of a window. For a hub, each departure gives the earliest arrival
//! at any of its stations and the vehicles taken; the answer is the median over the departures at
//! which it was reached, and only if that was at no fewer than `need` of them.

use crate::raptor::{Params, Scratch, query};
use crate::timetable::Timetable;

/// A hub as seen from one origin: the median seconds it takes and the median changes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Trip {
    pub seconds: i32,
    pub changes: u8,
}

fn median<T: Copy + Ord>(values: &mut [T]) -> T {
    values.sort_unstable();
    values[values.len() / 2]
}

/// For each hub (given as its stations), the typical trip from `origin`, or `None`.
///
/// An origin inside a hub's place gets there in no time with no change.
#[must_use]
pub fn to_hubs(
    tt: &Timetable,
    scratch: &mut Scratch,
    origin: u32,
    departures: &[i32],
    params: Params,
    hubs: &[Vec<u32>],
    need: usize,
) -> Vec<Option<Trip>> {
    let mut seconds: Vec<Vec<i32>> = vec![Vec::new(); hubs.len()];
    let mut changes: Vec<Vec<u8>> = vec![Vec::new(); hubs.len()];
    for &depart in departures {
        query(tt, scratch, origin, depart, params);
        for (j, stations) in hubs.iter().enumerate() {
            if stations.contains(&origin) {
                seconds[j].push(0);
                changes[j].push(0);
                continue;
            }
            // The earliest arrival at any station of the hub, the fewer vehicles on a tie.
            let best = stations
                .iter()
                .filter(|&&s| scratch.arrival(s) != crate::raptor::NEVER)
                .map(|&s| (scratch.arrival(s), scratch.vehicles(s)))
                .min();
            if let Some((arrival, vehicles)) = best {
                seconds[j].push(arrival - depart);
                changes[j].push(vehicles.saturating_sub(1));
            }
        }
    }
    seconds
        .iter_mut()
        .zip(changes.iter_mut())
        .map(|(s, c)| {
            (s.len() >= need && !s.is_empty()).then(|| Trip {
                seconds: median(s),
                changes: median(c),
            })
        })
        .collect()
}
