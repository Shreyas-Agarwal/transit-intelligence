//! The mix of modes behind a reach, and the way to the railway.

use std::sync::Arc;

use access::modes::{Named, Switches, mix, rail_stations, to_rail};
use access::timetable::{Input, TripIn};
use access::{Params, Scratch, Timetable, Work, profile};

const RAIL: u8 = 0;
const BUS: u8 = 1;

fn trip(route_key: i64, mode: u8, stops: &[u32], times: &[i32]) -> TripIn {
    TripIn {
        route_key,
        mode,
        stops: Arc::new(stops.to_vec()),
        arr: times.to_vec(),
        dep: times.to_vec(),
    }
}

/// A village (0) with a bus to a station forecourt (1), a two-minute walk from the platforms (2),
/// a train on to a city (3), and a tram stop there (4), its own place, with a tram to a suburb (5).
fn valley() -> Timetable {
    Timetable::build(Input {
        place_of: vec![0, 1, 1, 2, 2, 3],
        lat: vec![47.0; 6],
        lon: vec![8.0; 6],
        modes: vec!["rail".into(), "bus".into(), "tram".into()],
        trips: vec![
            trip(1, BUS, &[0, 1], &[300, 600]),
            trip(2, RAIL, &[2, 3], &[900, 1500]),
            trip(3, 2, &[4, 5], &[1800, 2100]),
        ],
        transfers: vec![(1, 2, 120), (2, 1, 120), (3, 4, 60)],
        ..Input::default()
    })
}

#[test]
fn journeys_are_counted_by_mode_and_switches_where_the_next_vehicle_is_boarded() {
    let tt = valley();
    let named = Named::of(&tt).unwrap();
    let mut scratch = Scratch::new(&tt, 6);
    let mut switches = Switches::new();
    let got = mix(
        &tt,
        &mut scratch,
        0,
        &[0],
        Params::default(),
        3600,
        named,
        Some(&mut switches),
    );
    // To the station (bus), the city (bus, rail) and the suburb (bus, rail, tram).
    assert_eq!((got.journeys, got.multimodal), (3, 2));
    assert_eq!((got.with_rail, got.bus_then_rail), (2, 2));
    assert_eq!(got.uses, vec![2, 3, 1]);
    let want: Switches = [((1, BUS, RAIL), 2), ((2, RAIL, 2), 1)].into();
    assert_eq!(switches, want);
}

#[test]
fn a_journey_longer_than_the_limit_is_not_counted() {
    let tt = valley();
    let mut scratch = Scratch::new(&tt, 6);
    let named = Named::of(&tt).unwrap();
    let got = mix(
        &tt,
        &mut scratch,
        0,
        &[0],
        Params::default(),
        1500,
        named,
        None,
    );
    assert_eq!(got.journeys, 2);
}

#[test]
fn a_train_that_starts_the_journey_is_not_fed_by_a_bus() {
    let tt = valley();
    let mut scratch = Scratch::new(&tt, 6);
    let named = Named::of(&tt).unwrap();
    let got = mix(
        &tt,
        &mut scratch,
        2,
        &[0],
        Params::default(),
        3600,
        named,
        None,
    );
    assert_eq!((got.with_rail, got.bus_then_rail), (2, 0));
}

#[test]
fn the_railway_is_where_a_train_can_be_boarded() {
    let tt = valley();
    assert_eq!(
        rail_stations(&tt, RAIL),
        vec![false, false, true, false, false, false],
        "the last stop of a train is not a place to board it"
    );
}

#[test]
fn the_time_to_the_railway_by_bus_and_on_foot() {
    let tt = valley();
    let rail = rail_stations(&tt, RAIL);
    let mut scratch = Scratch::new(&tt, 6);
    let bus = Params {
        mode_mask: 1 << BUS,
        ..Params::default()
    };
    let walk = Params {
        max_rounds: 0,
        ..Params::default()
    };
    let mut ask =
        |origin, params| to_rail(&tt, &mut scratch, origin, &[0, 200, 400], params, &rail, 2);
    // Leaving at 0 or 200 catches the bus at 300, on the platforms at 720; at 400 it is gone.
    assert_eq!(ask(0, bus), Some(720));
    assert_eq!(ask(0, walk), None);
    assert_eq!(ask(1, walk), Some(120));
    assert_eq!(ask(2, walk), Some(0));
}

struct Rng(u64);

impl Rng {
    fn below(&mut self, n: u64) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0 % n
    }
}

#[test]
fn there_is_one_journey_for_each_place_the_profile_counts_and_removing_a_mode_never_adds_one() {
    let mut seen = 0;
    for seed in 1..=200u64 {
        let mut rng = Rng(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1);
        let n = 6 + rng.below(8) as u32;
        let trips = (0..24)
            .map(|i| {
                let stops: Vec<u32> = (0..4).map(|_| rng.below(u64::from(n)) as u32).collect();
                let mut t = rng.below(2400) as i32;
                let times: Vec<i32> = (0..4)
                    .map(|_| {
                        t += 60 + rng.below(600) as i32;
                        t
                    })
                    .collect();
                trip(i, rng.below(3) as u8, &stops, &times)
            })
            .collect();
        let tt = Timetable::build(Input {
            place_of: (0..n).map(|s| s / 2).collect(),
            lat: vec![47.0; n as usize],
            lon: vec![8.0; n as usize],
            modes: vec!["rail".into(), "bus".into(), "tram".into()],
            trips,
            transfers: vec![(0, 3, 90), (3, 5, 200)],
            ..Input::default()
        });
        let named = Named::of(&tt).unwrap();
        let mut scratch = Scratch::new(&tt, 6);
        let mut work = Work::new(&tt, 1);
        let departures = [0, 300, 600];
        for origin in 0..n {
            let mut counts = |mode_mask| {
                let params = Params {
                    mode_mask,
                    ..Params::default()
                };
                let p = profile(
                    &tt,
                    &mut scratch,
                    &mut work,
                    origin,
                    &departures,
                    params,
                    &[3600],
                    2,
                );
                p.counts.iter().map(|c| c[0]).collect::<Vec<u32>>()
            };
            let all = counts(u32::MAX);
            for without in 0..3 {
                let fewer = counts(!(1 << without));
                assert!(fewer.iter().zip(&all).all(|(f, a)| f <= a), "seed {seed}");
            }
            let got = mix(
                &tt,
                &mut scratch,
                origin,
                &departures,
                Params::default(),
                3600,
                named,
                None,
            );
            assert_eq!(got.journeys, all.iter().sum::<u32>(), "seed {seed}");
            assert!(got.bus_then_rail <= got.with_rail && got.with_rail == got.uses[0]);
            seen += got.multimodal;
        }
    }
    assert!(seen > 500, "only {seen} journeys had more than one mode");
}
