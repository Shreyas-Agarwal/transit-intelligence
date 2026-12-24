//! A disruption on a small line, with the numbers worked out by hand.

use std::sync::Arc;

use access::compare::{Compared, Effect, Scenario, Totals, Use, compare};
use access::disruption::Disruption;
use access::timetable::{Input, TripIn};
use access::{Params, Scratch, Timetable};

fn trip(route_key: i64, mode: u8, stops: &[u32], times: &[i32]) -> TripIn {
    TripIn {
        route_key,
        mode,
        stops: Arc::new(stops.to_vec()),
        arr: times.to_vec(),
        dep: times.to_vec(),
    }
}

/// A train 0 – 1 – 2 in ten minutes a hop, and a way round by bus over 3, half an hour in all.
/// A bus from 2 goes on to 4.
fn ring() -> Input {
    Input {
        place_of: (0..5).collect(),
        lat: vec![47.0; 5],
        lon: vec![8.0; 5],
        modes: vec!["rail".into(), "bus".into()],
        trips: vec![
            trip(1, 0, &[0, 1, 2], &[0, 600, 1200]),
            trip(2, 1, &[0, 3], &[0, 900]),
            trip(3, 1, &[3, 2], &[1200, 1800]),
            trip(4, 1, &[2, 4], &[2400, 3000]),
        ],
        ..Input::default()
    }
}

/// From station 0 at 0: the journeys, what the disruption does, its totals, and the changes.
fn effect(taken_out: &Disruption) -> (Compared, Effect, Totals, Vec<u64>) {
    let input = ring();
    let scenario = Scenario {
        after: Timetable::build(taken_out.apply(input.clone()).unwrap()),
        cancelled: taken_out.cancelled_trips().unwrap(),
    };
    let tt = Timetable::build(input);
    let mut scratch = (Scratch::new(&tt, 6), Scratch::new(&tt, 6));
    let mut totals = [Totals::default()];
    let mut changes = Vec::new();
    let got = compare(
        &tt,
        &[scenario],
        &mut scratch,
        0,
        &[0],
        Params::default(),
        &[1800, 3600],
        &mut totals,
        Some(&mut changes),
    );
    let one = got.effects[0].clone();
    let [totals] = totals;
    (got, one, totals, changes)
}

#[test]
fn a_cancelled_train_loses_one_place_and_diverts_two_journeys() {
    let (all, got, totals, changes) = effect(&Disruption {
        trips: 4,
        cancelled: vec![0],
        no_change: vec![],
    });
    assert_eq!((all.journeys, got.lost, got.diverted), (4, 1, 2));
    // To 2 ten minutes later; to 4 at the same time, since the same bus waits for both.
    assert_eq!((got.later, got.extra_s), (1, 600));
    assert_eq!((totals.extra[0], totals.extra[10]), (1, 1));
    assert_eq!(
        (all.before, got.after),
        (vec![vec![3, 4]], vec![vec![2, 3]])
    );
    let link = |a, b, m| totals.links.get(&(a, b, m)).copied().unwrap_or_default();
    assert_eq!(
        link(0, 1, 0),
        Use {
            before: 2,
            after: 0
        }
    );
    assert_eq!(
        link(2, 3, 1),
        Use {
            before: 0,
            after: 2
        }
    );
    assert_eq!(
        link(2, 4, 1),
        Use {
            before: 1,
            after: 1
        }
    );
    assert_eq!(
        totals.changes[&3],
        Use {
            before: 0,
            after: 2
        }
    );
    assert_eq!(changes, vec![0, 0, 1, 0, 0]);
}

#[test]
fn where_no_change_is_possible_a_journey_still_ends() {
    let (all, got, ..) = effect(&Disruption {
        trips: 4,
        cancelled: vec![],
        no_change: vec![2],
    });
    assert_eq!((all.journeys, got.lost, got.diverted), (4, 1, 0));
}

#[test]
fn a_disruption_of_another_timetable_is_refused() {
    let wrong = Disruption {
        trips: 5,
        ..Disruption::default()
    };
    assert!(wrong.apply(ring()).is_err());
    let beyond = Disruption {
        trips: 4,
        cancelled: vec![4],
        no_change: vec![],
    };
    assert!(beyond.apply(ring()).is_err());
}
