//! What a disruption does to the journeys of one origin.
//!
//! A journey is one (departure, destination place) reached within the horizon in the undisturbed
//! timetable, by the earliest journey the search keeps. If that journey can still be made, nothing
//! changes for it. If not, another search on the disrupted timetable says whether the place is
//! still reached within the horizon (*diverted*) or not (*lost*), and how much later.

use std::collections::HashMap;

use crate::disruption::breaks;
use crate::raptor::{Leg, NEVER, Params, Scratch, Via, journey, query};
use crate::timetable::Timetable;

/// A link: the lower station, the higher one, the mode.
pub type Link = (u32, u32, u8);

/// Counts of the diverted journeys, before and after.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Use {
    pub before: u64,
    pub after: u64,
}

/// Totals over many origins, kept per thread.
#[derive(Debug, Clone, Default)]
pub struct Totals {
    /// `extra[m]`: diverted journeys that arrive `m` whole minutes later.
    pub extra: Vec<u64>,
    /// Journeys over each link, among the diverted ones.
    pub links: HashMap<Link, Use>,
    /// Vehicles boarded after another at each station, among the diverted journeys.
    pub changes: HashMap<u32, Use>,
}

impl Totals {
    pub fn add(&mut self, other: Self) {
        if self.extra.len() < other.extra.len() {
            self.extra.resize(other.extra.len(), 0);
        }
        for (m, n) in other.extra.into_iter().enumerate() {
            self.extra[m] += n;
        }
        for (k, u) in other.links {
            let to = self.links.entry(k).or_default();
            to.before += u.before;
            to.after += u.after;
        }
        for (k, u) in other.changes {
            let to = self.changes.entry(k).or_default();
            to.before += u.before;
            to.after += u.after;
        }
    }
}

/// What one disruption does to the journeys of one origin.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Effect {
    /// `after[d][i]`: places within `taus[i]` when leaving at `departures[d]`.
    pub after: Vec<Vec<u32>>,
    /// Reached within the horizon before, not after.
    pub lost: u32,
    /// Still reached within the horizon, by another journey.
    pub diverted: u32,
    /// Diverted, and later.
    pub later: u32,
    pub extra_s: u64,
}

/// The journeys of one origin in the undisturbed timetable, and what each disruption does.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Compared {
    /// As [`Effect::after`], undisturbed.
    pub before: Vec<Vec<u32>>,
    pub journeys: u32,
    pub effects: Vec<Effect>,
}

/// One disruption: the timetable that is left, and which trips of the whole one are cancelled.
#[derive(Debug)]
pub struct Scenario {
    pub after: Timetable,
    pub cancelled: Vec<bool>,
}

/// The best station of a destination place reached: `(place, arrival, vehicles, station)`.
type Target = (u32, i32, u8, u32);

fn targets(tt: &Timetable, scratch: &Scratch, own: u32, out: &mut Vec<Target>) {
    out.clear();
    out.extend(scratch.reached().filter_map(|(s, arrival, vehicles)| {
        let place = tt.place_of[s as usize];
        (place != own && tt.place_dest[place as usize]).then_some((place, arrival, vehicles, s))
    }));
    out.sort_unstable();
    out.dedup_by_key(|t| t.0);
}

fn within(found: &[Target], depart: i32, taus: &[i32]) -> Vec<u32> {
    taus.iter()
        .map(|&tau| found.iter().filter(|t| t.1 - depart <= tau).count() as u32)
        .collect()
}

fn stations_changed_at(legs: &[Leg]) -> impl Iterator<Item = u32> + '_ {
    legs.iter()
        .filter(|l| matches!(l.via, Via::Ride { .. }))
        .skip(1)
        .map(|l| l.from)
}

fn count_use(tt: &Timetable, legs: &[Leg], totals: &mut Totals, field: fn(&mut Use) -> &mut u64) {
    for leg in legs {
        if let Via::Ride {
            route, board, pos, ..
        } = leg.via
        {
            let r = &tt.routes[route as usize];
            for pair in r.stops[board as usize..=pos as usize].windows(2) {
                let (a, b) = (pair[0].min(pair[1]), pair[0].max(pair[1]));
                if a != b {
                    *field(totals.links.entry((a, b, r.mode)).or_default()) += 1;
                }
            }
        }
    }
    for s in stations_changed_at(legs) {
        *field(totals.changes.entry(s).or_default()) += 1;
    }
}

/// Compares the journeys of `origin` over `departures` in `tt` with those in each scenario, and
/// counts at which station the undisturbed journeys change, in `changes`, if it is given. `taus`
/// ascending; the horizon is in `params`.
///
/// The undisturbed search is made once. A scenario is searched only for the departures it touches.
///
/// # Panics
/// If a disrupted timetable reaches a place sooner, or later although its journey still stands:
/// both mean the two timetables do not belong together.
// The scratch space and the totals are the caller's, kept per thread.
#[allow(clippy::too_many_arguments)]
#[must_use]
pub fn compare(
    tt: &Timetable,
    scenarios: &[Scenario],
    scratch: &mut (Scratch, Scratch),
    origin: u32,
    departures: &[i32],
    params: Params,
    taus: &[i32],
    totals: &mut [Totals],
    mut changes: Option<&mut Vec<u64>>,
) -> Compared {
    let own = tt.place_of[origin as usize];
    let mut out = Compared {
        effects: vec![Effect::default(); scenarios.len()],
        ..Compared::default()
    };
    let (mut was, mut is) = (Vec::new(), Vec::new());
    for &depart in departures {
        query(tt, &mut scratch.0, origin, depart, params);
        targets(tt, &scratch.0, own, &mut was);
        let before = within(&was, depart, taus);
        out.journeys += was.len() as u32;
        let touched: Vec<bool> = scenarios
            .iter()
            .map(|s| scratch.0.touches(tt, &s.cancelled, &s.after.no_change))
            .collect();
        let legs: Vec<Vec<Leg>> = if changes.is_some() || touched.contains(&true) {
            was.iter()
                .map(|t| {
                    journey(tt, &scratch.0, origin, t.3)
                        .expect("a reached station has a journey from the origin")
                })
                .collect()
        } else {
            Vec::new()
        };
        if let Some(changes) = changes.as_deref_mut() {
            changes.resize(tt.n_stations, 0);
            for s in legs.iter().flat_map(|l| stations_changed_at(l)) {
                changes[s as usize] += 1;
            }
        }
        for (i, scenario) in scenarios.iter().enumerate() {
            let effect = &mut out.effects[i];
            if !touched[i] {
                effect.after.push(before.clone());
                continue;
            }
            // Journeys that still stand arrive when they did, and nothing arrives sooner than
            // before, so without a broken one the other search is not needed.
            let broken: Vec<bool> = legs
                .iter()
                .map(|l| breaks(tt, l, &scenario.cancelled, &scenario.after.no_change))
                .collect();
            if !broken.contains(&true) {
                effect.after.push(before.clone());
                continue;
            }
            scratch.1.fit(&scenario.after);
            query(&scenario.after, &mut scratch.1, origin, depart, params);
            targets(&scenario.after, &scratch.1, own, &mut is);
            effect.after.push(within(&is, depart, taus));
            divert(
                tt,
                &scenario.after,
                &scratch.1,
                origin,
                was.iter().zip(&legs).zip(&broken),
                &is,
                effect,
                &mut totals[i],
            );
        }
        out.before.push(before);
    }
    out
}

/// Counts the journeys of one departure (each target with its legs, and whether they are broken)
/// against what the search of the disrupted timetable reached (`is`).
#[allow(clippy::too_many_arguments)]
fn divert<'a>(
    tt: &Timetable,
    closed: &Timetable,
    after: &Scratch,
    origin: u32,
    was: impl Iterator<Item = ((&'a Target, &'a Vec<Leg>), &'a bool)>,
    is: &[Target],
    effect: &mut Effect,
    totals: &mut Totals,
) {
    let mut found = is.iter().peekable();
    for ((&(place, arrival, _, _), legs), &broken) in was {
        while found.next_if(|t| t.0 < place).is_some() {}
        let now = found.peek().filter(|t| t.0 == place);
        let extra = now.map_or(NEVER, |t| t.1) - arrival;
        assert!(extra >= 0, "a disruption made a journey faster");
        if !broken {
            assert_eq!(extra, 0, "an unbroken journey changed");
            continue;
        }
        let Some(&&(_, _, _, reached)) = now else {
            effect.lost += 1;
            continue;
        };
        effect.diverted += 1;
        effect.later += u32::from(extra > 0);
        effect.extra_s += extra as u64;
        let minutes = extra as usize / 60;
        if totals.extra.len() <= minutes {
            totals.extra.resize(minutes + 1, 0);
        }
        totals.extra[minutes] += 1;
        count_use(tt, legs, totals, |u| &mut u.before);
        let other = journey(closed, after, origin, reached)
            .expect("a reached station has a journey from the origin");
        count_use(closed, &other, totals, |u| &mut u.after);
    }
}
