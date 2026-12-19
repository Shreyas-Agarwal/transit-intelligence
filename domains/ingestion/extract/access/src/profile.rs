//! What one origin reaches over a departure window.
//!
//! A single departure is lumpy: missing a bus by a minute changes what is reachable a lot. So an
//! origin is searched at several departures and judged over all of them: the count of places
//! reached within each τ at each departure (their median is R), and the places reached within τ at
//! *at least half* of the departures (the typical reach, which feeds destination accessibility).

use crate::raptor::{NEVER, Params, Scratch, query};
use crate::timetable::Timetable;

/// Reusable memory for [`profile`], one per thread.
#[derive(Debug)]
pub struct Work {
    best: Vec<i32>,
    seen: Vec<u32>,
    hits: Vec<u8>,
    hit_places: Vec<u32>,
    is_hit: Vec<bool>,
}

impl Work {
    #[must_use]
    pub fn new(tt: &Timetable, n_taus: usize) -> Self {
        Self {
            best: vec![NEVER; tt.n_places],
            seen: Vec::new(),
            hits: vec![0; tt.n_places * n_taus],
            hit_places: Vec::new(),
            is_hit: vec![false; tt.n_places],
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Profile {
    /// `counts[d][i]`: places reached within `taus[i]` when leaving at `departures[d]`, not
    /// counting the origin's own place.
    pub counts: Vec<Vec<u32>>,
    /// `reached[d]`: stations reached at all (within the horizon) at departure `d`.
    pub reached: Vec<u32>,
    /// `typical[i]`: the places reached within `taus[i]` at no fewer than `need` departures,
    /// ascending.
    pub typical: Vec<Vec<u32>>,
}

/// Searches `origin` at every departure and gathers the counts and the typical reach.
// The three buffers are the caller's reusable scratch space, kept apart so a thread owns its own.
#[allow(clippy::too_many_arguments)]
pub fn profile(
    tt: &Timetable,
    scratch: &mut Scratch,
    work: &mut Work,
    origin: u32,
    departures: &[i32],
    params: Params,
    taus: &[i32],
    need: u8,
) -> Profile {
    let own = tt.place_of[origin as usize] as usize;
    let k = taus.len();
    let mut counts = Vec::with_capacity(departures.len());
    let mut reached = Vec::with_capacity(departures.len());
    for &depart in departures {
        query(tt, scratch, origin, depart, params);
        work.seen.clear();
        let mut stations = 0u32;
        for (s, a, _) in scratch.reached() {
            stations += 1;
            let p = tt.place_of[s as usize] as usize;
            if work.best[p] == NEVER {
                work.seen.push(p as u32);
            }
            work.best[p] = work.best[p].min(a);
        }
        let mut row = vec![0u32; k];
        for &p in &work.seen {
            let p = p as usize;
            let took = work.best[p] - depart;
            work.best[p] = NEVER;
            if p == own || !tt.place_dest[p] {
                continue;
            }
            for (i, &tau) in taus.iter().enumerate() {
                if took <= tau {
                    row[i] += 1;
                    work.hits[p * k + i] += 1;
                }
            }
            if !work.is_hit[p] {
                work.is_hit[p] = true;
                work.hit_places.push(p as u32);
            }
        }
        counts.push(row);
        reached.push(stations);
    }
    let mut typical = vec![Vec::new(); k];
    for &p in &work.hit_places {
        let p = p as usize;
        for (i, list) in typical.iter_mut().enumerate() {
            if work.hits[p * k + i] >= need {
                list.push(p as u32);
            }
            work.hits[p * k + i] = 0;
        }
        work.is_hit[p] = false;
    }
    work.hit_places.clear();
    for list in &mut typical {
        list.sort_unstable();
    }
    Profile {
        counts,
        reached,
        typical,
    }
}
