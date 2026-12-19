//! The engine against an independent reference, on random timetables.
//!
//! The reference is a label-setting search over the *original trips*: it knows nothing of routes,
//! splitting or rounds. If both agree on the earliest arrival at every station, for every origin
//! and departure, over many random timetables with overtaking trips, repeated stations and
//! chained transfers, the engine is right where it matters. Every journey it reports is also
//! rebuilt leg by leg and checked against the trips.

use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::sync::Arc;

use access::raptor::{Leg, NEVER, Via, journey, query};
use access::timetable::{Input, TripIn};
use access::{Params, Scratch, Timetable};

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }

    fn range(&mut self, lo: i32, hi: i32) -> i32 {
        lo + self.below((hi - lo + 1) as u64) as i32
    }
}

fn random_input(rng: &mut Rng) -> Input {
    let n = rng.range(4, 14) as usize;
    let mut input = Input {
        place_of: (0..n as u32).collect(),
        lat: vec![47.0; n],
        lon: vec![8.0; n],
        modes: vec!["rail".into(), "bus".into(), "tram".into()],
        ..Input::default()
    };
    for route_key in 0..rng.range(2, 9) {
        let len = rng.range(2, 6) as usize;
        let mut stops: Vec<u32> = Vec::new();
        for _ in 0..len {
            // Sometimes the same station twice in a row: a change of platform.
            if !stops.is_empty() && rng.below(8) == 0 {
                stops.push(*stops.last().unwrap());
            } else {
                stops.push(rng.below(n as u64) as u32);
            }
        }
        let stops = Arc::new(stops);
        let mode = rng.below(3) as u8;
        for _ in 0..rng.range(1, 8) {
            let mut t = rng.range(6 * 3600, 10 * 3600);
            let (mut arr, mut dep) = (Vec::new(), Vec::new());
            for i in 0..len {
                // Random hop times, so that some trips overtake others.
                t += if i == 0 { 0 } else { rng.range(60, 1200) };
                arr.push(t);
                t += rng.range(0, 120);
                dep.push(t);
            }
            input.trips.push(TripIn {
                route_key: i64::from(route_key),
                mode,
                stops: Arc::clone(&stops),
                arr,
                dep,
            });
        }
    }
    for _ in 0..rng.range(0, 10) {
        // Feed transfers join different stations; a station has no transfer to itself.
        let (a, b) = (rng.below(n as u64) as u32, rng.below(n as u64) as u32);
        if a == b {
            continue;
        }
        input.transfers.push((a, b, rng.range(30, 900)));
        if rng.below(2) == 0 {
            input.transfers.push((b, a, rng.range(30, 900)));
        }
    }
    input
}

/// Earliest arrival at every station, by label-setting over states (station, kind of arrival).
fn reference(
    input: &Input,
    origin: u32,
    depart: i32,
    change: i32,
    limit: i32,
    modes: u32,
) -> Vec<i32> {
    let n = input.place_of.len();
    // best[s][0]: by vehicle, best[s][1]: on foot (and the origin itself).
    let mut best = vec![[NEVER; 2]; n];
    let mut heap = BinaryHeap::new();
    best[origin as usize][1] = depart;
    heap.push(Reverse((depart, origin, 1usize)));
    while let Some(Reverse((t, s, kind))) = heap.pop() {
        if t > best[s as usize][kind] {
            continue;
        }
        let ready = if kind == 0 { t + change } else { t };
        for &(from, to, secs) in &input.transfers {
            let arrive = t + secs;
            if from == s && arrive <= limit && arrive < best[to as usize][1] {
                best[to as usize][1] = arrive;
                heap.push(Reverse((arrive, to, 1)));
            }
        }
        for trip in &input.trips {
            if (modes >> u32::from(trip.mode)) & 1 == 0 {
                continue;
            }
            for p in 0..trip.stops.len() {
                if trip.stops[p] != s || trip.dep[p] < ready {
                    continue;
                }
                for q in p + 1..trip.stops.len() {
                    let (to, arrive) = (trip.stops[q], trip.arr[q]);
                    if arrive <= limit && arrive < best[to as usize][0] {
                        best[to as usize][0] = arrive;
                        heap.push(Reverse((arrive, to, 0)));
                    }
                }
            }
        }
    }
    best.iter().map(|b| b[0].min(b[1])).collect()
}

/// A journey is valid if it starts at the origin, each leg starts where the last ended, every ride
/// is a real trip leaving and arriving when it says, a change has the change time, and it ends at
/// the target at the arrival the search reported.
fn check_journey(tt: &Timetable, legs: &[Leg], origin: u32, target: u32, depart: i32, change: i32) {
    assert_eq!(legs.first().map(|l| l.from), Some(origin));
    assert_eq!(legs.last().map(|l| l.to), Some(target));
    let mut here = origin;
    let mut free_at = depart; // when we stand at `here`
    let mut by_vehicle = false;
    for leg in legs {
        assert_eq!(leg.from, here, "legs are not connected");
        match leg.via {
            Via::Ride {
                route,
                trip,
                board,
                pos,
                arrive,
            } => {
                let r = &tt.routes[route as usize];
                assert_eq!(r.stops[board as usize], leg.from);
                assert_eq!(r.stops[pos as usize], leg.to);
                assert_eq!(r.dep_at(trip as usize, board as usize), leg.depart);
                assert_eq!(r.arr_at(trip as usize, pos as usize), arrive);
                assert!(board < pos);
                let ready = if by_vehicle {
                    free_at + change
                } else {
                    free_at
                };
                assert!(
                    leg.depart >= ready,
                    "boarded before ready: {} < {ready}",
                    leg.depart
                );
                by_vehicle = true;
            }
            Via::Walk { at, .. } => {
                assert!(at >= free_at, "walk starts before arriving");
                assert_eq!(leg.depart, at);
                by_vehicle = false;
            }
            _ => panic!("a journey holds only rides and walks"),
        }
        assert!(leg.arrive >= leg.depart);
        here = leg.to;
        free_at = leg.arrive;
    }
}

fn run_case(seed: u64, modes: u32) -> usize {
    let mut rng = Rng(seed);
    let input = random_input(&mut rng);
    let tt = Timetable::build(input.clone());
    let n = tt.n_stations;
    let change = rng.range(0, 300);
    let params = Params {
        max_rounds: 20,
        horizon_s: 86_400,
        change_s: change,
        mode_mask: modes,
    };
    let mut scratch = Scratch::new(&tt, 20);
    let mut checked = 0;
    for origin in 0..n as u32 {
        for _ in 0..3 {
            let depart = rng.range(5 * 3600, 11 * 3600);
            query(&tt, &mut scratch, origin, depart, params);
            let want = reference(
                &input,
                origin,
                depart,
                change,
                depart + params.horizon_s,
                modes,
            );
            for s in 0..n as u32 {
                assert_eq!(
                    scratch.arrival(s),
                    want[s as usize],
                    "seed {seed} origin {origin} depart {depart} station {s}"
                );
                if s != origin && scratch.arrival(s) != NEVER {
                    let legs = journey(&tt, &scratch, origin, s).unwrap_or_else(|| {
                        panic!("seed {seed}: no journey to reached station {s}")
                    });
                    check_journey(&tt, &legs, origin, s, depart, change);
                    assert_eq!(legs.last().unwrap().arrive, scratch.arrival(s));
                    let rides = legs
                        .iter()
                        .filter(|l| matches!(l.via, Via::Ride { .. }))
                        .count();
                    assert!(
                        rides <= usize::from(scratch.vehicles(s)),
                        "more rides than rounds"
                    );
                    checked += 1;
                }
            }
        }
    }
    checked
}

#[test]
fn engine_equals_reference_on_random_timetables() {
    let mut journeys = 0;
    for seed in 1..=400u64 {
        journeys += run_case(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1, u32::MAX);
    }
    // The test is only worth something if journeys were actually found.
    assert!(journeys > 5_000, "only {journeys} journeys were checked");
    println!("{journeys} journeys checked against the reference");
}

#[test]
fn engine_equals_reference_with_modes_removed() {
    for seed in 1..=200u64 {
        // Without bus (mode 1), and with rail only.
        run_case(seed.wrapping_mul(0x2545_F491_4F6C_DD1D) | 1, 0b101);
        run_case(seed.wrapping_mul(0x2545_F491_4F6C_DD1D) | 1, 0b001);
    }
}

#[test]
fn a_later_foot_arrival_can_beat_an_earlier_vehicle_arrival() {
    // Station 0 -> 1 by rail, arriving 100. A walk 2 -> 1 gets there at 150. A bus leaves 1 at
    // 200. With a change time of 120 the vehicle arrival is ready at 220 and misses the bus; the
    // walking arrival is ready at 150 and catches it.
    let stops_a = Arc::new(vec![0, 1]);
    let stops_b = Arc::new(vec![1, 3]);
    let input = Input {
        place_of: vec![0, 1, 2, 3],
        lat: vec![47.0; 4],
        lon: vec![8.0; 4],
        modes: vec!["rail".into(), "bus".into()],
        trips: vec![
            TripIn {
                route_key: 1,
                mode: 0,
                stops: stops_a,
                arr: vec![0, 100],
                dep: vec![0, 100],
            },
            TripIn {
                route_key: 2,
                mode: 1,
                stops: stops_b,
                arr: vec![200, 300],
                dep: vec![200, 300],
            },
        ],
        // Origin 0 walks to 2 (50 s) and 2 walks to 1 (100 s): foot arrival at 1 at 150.
        transfers: vec![(0, 2, 50), (2, 1, 100)],
    };
    let tt = Timetable::build(input.clone());
    let mut scratch = Scratch::new(&tt, 6);
    let params = Params {
        change_s: 120,
        ..Params::default()
    };
    query(&tt, &mut scratch, 0, 0, params);
    assert_eq!(
        scratch.arrival(1),
        100,
        "the vehicle arrival is the earlier arrival"
    );
    assert_eq!(
        scratch.arrival(3),
        300,
        "but the walking arrival catches the bus at 200"
    );
    assert_eq!(reference(&input, 0, 0, 120, 5400, u32::MAX)[3], 300);
}

#[test]
fn more_rounds_and_a_wider_horizon_never_make_an_arrival_later() {
    for seed in 1..=150u64 {
        let mut rng = Rng(seed.wrapping_mul(0xD6E8_FEB8_6659_FD93) | 1);
        let tt = Timetable::build(random_input(&mut rng));
        let depart = rng.range(5 * 3600, 9 * 3600);
        let mut scratch = Scratch::new(&tt, 8);
        for origin in 0..tt.n_stations as u32 {
            let mut earlier: Option<Vec<i32>> = None;
            for rounds in 1..=8 {
                let params = Params {
                    max_rounds: rounds,
                    horizon_s: 86_400,
                    ..Params::default()
                };
                query(&tt, &mut scratch, origin, depart, params);
                let now: Vec<i32> = (0..tt.n_stations as u32)
                    .map(|s| scratch.arrival(s))
                    .collect();
                if let Some(before) = &earlier {
                    assert!(
                        now.iter().zip(before).all(|(a, b)| a <= b),
                        "seed {seed}: a round made an arrival later"
                    );
                }
                // Nothing arrives before it left.
                assert!(now.iter().all(|&a| a == NEVER || a >= depart));
                earlier = Some(now);
            }
            let narrow = Params {
                max_rounds: 8,
                horizon_s: 1800,
                ..Params::default()
            };
            query(&tt, &mut scratch, origin, depart, narrow);
            for (s, a, _) in scratch.reached() {
                assert!(
                    a <= depart + 1800,
                    "station {s} reached at {a} beyond the horizon"
                );
            }
        }
    }
}
