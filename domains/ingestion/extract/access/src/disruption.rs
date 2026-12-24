//! What is taken out of a timetable before it is searched: whole trips, and stations where a
//! journey can no longer change.
//!
//! Which trips a closed corridor, a removed line or a thinner service cancels is decided on the
//! Python side (`access_closures.py`), which writes one `disruption.json`. The engine does not know
//! why a trip is gone. A trip is cancelled whole, and nothing replaces it.

use std::path::Path;

use anyhow::{Context, Result, ensure};
use serde::Deserialize;

use crate::raptor::{Leg, Via};
use crate::timetable::{Input, Timetable};

#[derive(Debug, Clone, Default, Deserialize)]
pub struct Disruption {
    /// Rows of the `trips.parquet` the file was written for, so it is not applied to another.
    pub trips: usize,
    /// Row numbers in `trips.parquet`.
    pub cancelled: Vec<u32>,
    /// `station_idx` of the stations where no change is possible. A vehicle still calls there: a
    /// journey can start, end or ride through.
    pub no_change: Vec<u32>,
}

impl Disruption {
    /// # Errors
    /// If the file cannot be read or is not a disruption.
    pub fn read(path: &Path) -> Result<Self> {
        let text =
            std::fs::read_to_string(path).with_context(|| format!("reading {}", path.display()))?;
        serde_json::from_str(&text).with_context(|| format!("in {}", path.display()))
    }

    /// The timetable's input with the disruption applied.
    ///
    /// # Errors
    /// If it was written for another timetable.
    pub fn apply(&self, mut input: Input) -> Result<Input> {
        ensure!(
            self.trips == input.trips.len(),
            "the disruption is for a timetable of {} trips, this one has {}",
            self.trips,
            input.trips.len()
        );
        let gone = flags(&self.cancelled, input.trips.len())?;
        input.no_change = flags(&self.no_change, input.place_of.len())?;
        let mut row = 0;
        input.trips.retain(|_| {
            row += 1;
            !gone[row - 1]
        });
        Ok(input)
    }

    /// Per trip of the undisturbed timetable, whether it is cancelled.
    ///
    /// # Errors
    /// If a trip is not in the timetable.
    pub fn cancelled_trips(&self) -> Result<Vec<bool>> {
        flags(&self.cancelled, self.trips)
    }
}

fn flags(of: &[u32], n: usize) -> Result<Vec<bool>> {
    let mut out = vec![false; n];
    for &i in of {
        *out.get_mut(i as usize)
            .with_context(|| format!("number {i} is out of range, there are {n}"))? = true;
    }
    Ok(out)
}

/// `input` with the disruption in `path` applied, or as it is without one.
///
/// # Errors
/// If the file cannot be read or was written for another timetable.
pub fn disrupted(input: Input, path: Option<&Path>) -> Result<Input> {
    match path {
        Some(path) => Disruption::read(path)?.apply(input),
        None => Ok(input),
    }
}

/// Whether a journey of the undisturbed timetable `tt` can no longer be made as it is: it rides a
/// cancelled trip, or changes (boards or walks on after a ride) where that is not possible.
#[must_use]
pub fn breaks(tt: &Timetable, legs: &[Leg], cancelled: &[bool], no_change: &[bool]) -> bool {
    let mut ridden = false;
    for leg in legs {
        if ridden && no_change[leg.from as usize] {
            return true;
        }
        if let Via::Ride { route, trip, .. } = leg.via {
            ridden = true;
            if cancelled[tt.routes[route as usize].ids[trip as usize] as usize] {
                return true;
            }
        }
    }
    false
}
