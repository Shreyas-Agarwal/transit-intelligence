//! Which modes the journeys behind a reach are made of, and how a station gets to the railway.
//!
//! For every departure of a window and every destination place within a time limit, the earliest
//! journey is rebuilt leg by leg from the parent pointers. One journey stands for one (departure,
//! place): to the place's station with the earliest arrival, the fewest vehicles on a tie. Other
//! journeys may arrive at the same minute; the one counted is the one the search kept.

use std::collections::BTreeMap;

use crate::raptor::{Leg, NEVER, Params, Scratch, journey, query};
use crate::timetable::Timetable;

/// What the journeys of one origin are made of; every number counts journeys.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Mix {
    pub journeys: u32,
    /// Journeys that ride more than one mode.
    pub multimodal: u32,
    /// Journeys with a ride by rail.
    pub with_rail: u32,
    /// Journeys with a ride by rail whose first ride is by bus.
    pub bus_then_rail: u32,
    /// By mode: journeys that ride it at all.
    pub uses: Vec<u32>,
}

/// `(place, mode left, mode boarded)` to the number of times a journey switched so there. A switch
/// is counted at the place where the next vehicle is boarded.
pub type Switches = BTreeMap<(u32, u8, u8), u64>;

/// The rail and bus modes of a timetable, by index.
#[derive(Debug, Clone, Copy)]
pub struct Named {
    pub rail: u8,
    pub bus: u8,
}

impl Named {
    /// `None` if the timetable has no mode called `rail` or none called `bus`.
    #[must_use]
    pub fn of(tt: &Timetable) -> Option<Self> {
        let find = |name| tt.modes.iter().position(|m| m == name).map(|i| i as u8);
        Some(Self {
            rail: find("rail")?,
            bus: find("bus")?,
        })
    }
}

/// Adds one journey to the counts.
pub fn count(
    tt: &Timetable,
    legs: &[Leg],
    named: Named,
    mix: &mut Mix,
    switches: Option<&mut Switches>,
) {
    let rides: Vec<(u8, u32)> = legs
        .iter()
        .filter_map(|l| l.mode.map(|m| (m, l.from)))
        .collect();
    let ridden = rides.iter().fold(0u32, |set, &(m, _)| set | 1 << m);
    mix.uses.resize(tt.modes.len(), 0);
    mix.journeys += 1;
    for (m, uses) in mix.uses.iter_mut().enumerate() {
        *uses += (ridden >> m) & 1;
    }
    mix.multimodal += u32::from(ridden.count_ones() > 1);
    if (ridden >> named.rail) & 1 == 1 {
        mix.with_rail += 1;
        mix.bus_then_rail += u32::from(rides[0].0 == named.bus);
    }
    if let Some(switches) = switches {
        for pair in rides.windows(2) {
            let ((left, _), (boarded, at)) = (pair[0], pair[1]);
            if left != boarded {
                *switches
                    .entry((tt.place_of[at as usize], left, boarded))
                    .or_default() += 1;
            }
        }
    }
}

// The scratch space and the switch counts are the caller's, kept per thread.
#[allow(clippy::too_many_arguments)]
/// The mix of the earliest journeys from `origin` to every destination place within `limit`
/// seconds, over `departures`.
#[must_use]
pub fn mix(
    tt: &Timetable,
    scratch: &mut Scratch,
    origin: u32,
    departures: &[i32],
    params: Params,
    limit: i32,
    named: Named,
    mut switches: Option<&mut Switches>,
) -> Mix {
    let own = tt.place_of[origin as usize];
    let mut out = Mix {
        uses: vec![0; tt.modes.len()],
        ..Mix::default()
    };
    let mut targets: Vec<(u32, i32, u8, u32)> = Vec::new();
    for &depart in departures {
        query(tt, scratch, origin, depart, params);
        targets.clear();
        targets.extend(scratch.reached().filter_map(|(s, arrival, vehicles)| {
            let place = tt.place_of[s as usize];
            (place != own && tt.place_dest[place as usize] && arrival - depart <= limit)
                .then_some((place, arrival, vehicles, s))
        }));
        targets.sort_unstable();
        targets.dedup_by_key(|t| t.0);
        for &(_, _, _, station) in &targets {
            let legs = journey(tt, scratch, origin, station)
                .expect("a reached station has a journey from the origin");
            count(tt, &legs, named, &mut out, switches.as_deref_mut());
        }
    }
    out
}

/// Whether a train can be boarded at each station: a rail route calls there before its last stop.
#[must_use]
pub fn rail_stations(tt: &Timetable, rail: u8) -> Vec<bool> {
    let mut out = vec![false; tt.n_stations];
    for route in tt.routes.iter().filter(|r| r.mode == rail) {
        for &s in &route.stops[..route.stops.len() - 1] {
            out[s as usize] = true;
        }
    }
    out
}

/// The median seconds from `origin` to the nearest rail station (`stations`), over the departures
/// that reach one; `None` if fewer than `need` do.
#[must_use]
pub fn to_rail(
    tt: &Timetable,
    scratch: &mut Scratch,
    origin: u32,
    departures: &[i32],
    params: Params,
    stations: &[bool],
    need: usize,
) -> Option<i32> {
    if stations[origin as usize] {
        return Some(0);
    }
    let mut seconds: Vec<i32> = departures
        .iter()
        .filter_map(|&depart| {
            query(tt, scratch, origin, depart, params);
            scratch
                .reached()
                .filter(|&(s, _, _)| stations[s as usize])
                .map(|(_, arrival, _)| arrival)
                .min()
                .filter(|&a| a != NEVER)
                .map(|a| a - depart)
        })
        .collect();
    seconds.sort_unstable();
    (!seconds.is_empty() && seconds.len() >= need).then(|| seconds[seconds.len() / 2])
}
