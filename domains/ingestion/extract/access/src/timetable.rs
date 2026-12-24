//! The timetable of one service date, in the shape the search wants.

use std::collections::BTreeMap;

/// Raw input: what [`crate::load`] reads, or a test builds by hand.
#[derive(Debug, Clone, Default)]
pub struct Input {
    /// Place index of each station.
    pub place_of: Vec<u32>,
    /// Whether each place counts as a destination; empty means all do.
    pub place_dest: Vec<bool>,
    pub lat: Vec<f64>,
    pub lon: Vec<f64>,
    pub modes: Vec<String>,
    pub trips: Vec<TripIn>,
    /// `(from, to, seconds)`: walking between stations.
    pub transfers: Vec<(u32, u32, i32)>,
    /// Stations where a journey may start or end but not change; empty means none.
    pub no_change: Vec<bool>,
}

#[derive(Debug, Clone)]
pub struct TripIn {
    /// Trips with the same key call at the same stations in the same order.
    pub route_key: i64,
    pub mode: u8,
    pub stops: std::sync::Arc<Vec<u32>>,
    pub arr: Vec<i32>,
    pub dep: Vec<i32>,
}

/// A route: trips that call at the same stations in the same order and never overtake each other.
#[derive(Debug)]
pub struct Route {
    pub stops: Vec<u32>,
    pub mode: u8,
    pub n_trips: usize,
    /// Trip-major: trip `t` at position `p` is `t * stops.len() + p`.
    pub arr: Vec<i32>,
    pub dep: Vec<i32>,
    /// The position of each trip in [`Input::trips`].
    pub ids: Vec<u32>,
}

impl Route {
    #[must_use]
    pub fn dep_at(&self, trip: usize, pos: usize) -> i32 {
        self.dep[trip * self.stops.len() + pos]
    }

    #[must_use]
    pub fn arr_at(&self, trip: usize, pos: usize) -> i32 {
        self.arr[trip * self.stops.len() + pos]
    }
}

#[derive(Debug)]
pub struct Timetable {
    pub n_stations: usize,
    pub n_places: usize,
    pub place_of: Vec<u32>,
    pub place_dest: Vec<bool>,
    pub lat: Vec<f64>,
    pub lon: Vec<f64>,
    pub modes: Vec<String>,
    pub routes: Vec<Route>,
    /// CSR: the `(route, position)` pairs that call at each station.
    pub at_off: Vec<u32>,
    pub at: Vec<(u32, u32)>,
    /// CSR: walking transfers out of each station.
    pub foot_off: Vec<u32>,
    pub foot: Vec<(u32, i32)>,
    pub n_trips: usize,
    /// Per station: no change of vehicle here, by any means (see [`Input::no_change`]).
    pub no_change: Vec<bool>,
}

/// `later` overtakes nothing in `earlier`: at every stop it arrives and leaves no sooner.
fn follows(earlier: (&[i32], &[i32]), later: (&[i32], &[i32])) -> bool {
    earlier.0.iter().zip(later.0).all(|(a, b)| a <= b)
        && earlier.1.iter().zip(later.1).all(|(a, b)| a <= b)
}

impl Timetable {
    /// Groups trips into routes, splitting a group wherever a trip would overtake another.
    ///
    /// # Panics
    /// If a trip's times and stops differ in length.
    #[must_use]
    pub fn build(input: Input) -> Self {
        let n_stations = input.place_of.len();
        let mut groups: BTreeMap<(i64, u8), Vec<usize>> = BTreeMap::new();
        for (i, trip) in input.trips.iter().enumerate() {
            assert_eq!(trip.stops.len(), trip.arr.len());
            assert_eq!(trip.stops.len(), trip.dep.len());
            groups
                .entry((trip.route_key, trip.mode))
                .or_default()
                .push(i);
        }

        let mut routes: Vec<Route> = Vec::new();
        for ((_, mode), mut members) in groups {
            members.sort_by_key(|&i| {
                let t = &input.trips[i];
                (t.dep[0], *t.arr.last().unwrap_or(&0), i)
            });
            // Each sub-route keeps the last trip assigned to it.
            let mut subs: Vec<(Vec<usize>, usize)> = Vec::new();
            for i in members {
                let t = &input.trips[i];
                let slot = subs.iter().position(|(_, last)| {
                    let p = &input.trips[*last];
                    follows((&p.arr, &p.dep), (&t.arr, &t.dep))
                });
                match slot {
                    Some(s) => {
                        subs[s].0.push(i);
                        subs[s].1 = i;
                    }
                    None => subs.push((vec![i], i)),
                }
            }
            for (trip_ids, _) in subs {
                let first = &input.trips[trip_ids[0]];
                let mut route = Route {
                    stops: first.stops.as_ref().clone(),
                    mode,
                    n_trips: trip_ids.len(),
                    arr: Vec::with_capacity(trip_ids.len() * first.stops.len()),
                    dep: Vec::with_capacity(trip_ids.len() * first.stops.len()),
                    ids: trip_ids.iter().map(|&i| i as u32).collect(),
                };
                for i in trip_ids {
                    route.arr.extend_from_slice(&input.trips[i].arr);
                    route.dep.extend_from_slice(&input.trips[i].dep);
                }
                routes.push(route);
            }
        }

        let mut per_station: Vec<Vec<(u32, u32)>> = vec![Vec::new(); n_stations];
        for (r, route) in routes.iter().enumerate() {
            for (p, &s) in route.stops.iter().enumerate() {
                per_station[s as usize].push((r as u32, p as u32));
            }
        }
        let (at_off, at) = csr(&per_station);

        let mut feet: Vec<Vec<(u32, i32)>> = vec![Vec::new(); n_stations];
        for &(from, to, secs) in &input.transfers {
            if from != to {
                feet[from as usize].push((to, secs));
            }
        }
        let (foot_off, foot) = csr(&feet);

        let n_places = input.place_of.iter().max().map_or(0, |m| *m as usize + 1);
        let place_dest = if input.place_dest.is_empty() {
            vec![true; n_places]
        } else {
            assert_eq!(
                input.place_dest.len(),
                n_places,
                "one destination flag per place"
            );
            input.place_dest
        };
        let n_trips = routes.iter().map(|r| r.n_trips).sum();
        let mut no_change = input.no_change;
        no_change.resize(n_stations, false);
        Self {
            n_stations,
            n_places,
            place_of: input.place_of,
            place_dest,
            lat: input.lat,
            lon: input.lon,
            modes: input.modes,
            routes,
            at_off,
            at,
            foot_off,
            foot,
            n_trips,
            no_change,
        }
    }

    #[must_use]
    pub fn routes_at(&self, station: usize) -> &[(u32, u32)] {
        &self.at[self.at_off[station] as usize..self.at_off[station + 1] as usize]
    }

    #[must_use]
    pub fn feet_from(&self, station: usize) -> &[(u32, i32)] {
        &self.foot[self.foot_off[station] as usize..self.foot_off[station + 1] as usize]
    }
}

fn csr<T: Copy>(lists: &[Vec<T>]) -> (Vec<u32>, Vec<T>) {
    let mut off = Vec::with_capacity(lists.len() + 1);
    let mut data = Vec::new();
    off.push(0);
    for list in lists {
        data.extend_from_slice(list);
        off.push(data.len() as u32);
    }
    (off, data)
}
