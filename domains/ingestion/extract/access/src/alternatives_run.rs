//! `access alternatives`: every origin's R(60) without the link most of its trips use.

use std::path::PathBuf;
use std::sync::Arc;

use access::alternatives::{Busiest, busiest_link, median, without_link};
use access::{Params, Scratch, Timetable, load};
use anyhow::Result;
use arrow_array::{ArrayRef, Float64Array, UInt32Array};
use arrow_schema::{DataType, Field};

use crate::modes_run::write;

const TAU: i32 = 3600;

pub struct Job {
    pub timetable: PathBuf,
    pub out: PathBuf,
    pub depart: i32,
    pub window: i32,
    pub step: i32,
    pub rounds: usize,
    pub threads: usize,
}

struct Row {
    origin: u32,
    link: Busiest,
    with: f64,
    without: f64,
}

/// # Errors
/// If the timetable cannot be read or the output cannot be written.
pub fn run(job: &Job) -> Result<()> {
    let (input, _) = load::load(&job.timetable)?;
    let tt = Timetable::build(input);
    let departures: Vec<i32> = (0..)
        .map(|i| job.depart + i * job.step)
        .take_while(|d| *d < job.depart + job.window)
        .collect();
    let params = Params {
        max_rounds: job.rounds,
        horizon_s: TAU,
        ..Params::default()
    };
    let threads = if job.threads == 0 {
        std::thread::available_parallelism().map_or(1, usize::from)
    } else {
        job.threads
    };
    let origins: Vec<u32> = (0..tt.n_stations as u32).collect();
    let mut rows: Vec<Row> = Vec::with_capacity(origins.len());
    std::thread::scope(|scope| {
        let handles: Vec<_> = origins
            .chunks(origins.len().div_ceil(threads).max(1))
            .map(|chunk| {
                let (tt, departures) = (&tt, &departures);
                scope.spawn(move || {
                    let mut scratch = Scratch::new(tt, job.rounds);
                    chunk
                        .iter()
                        .filter_map(|&origin| {
                            let link = busiest_link(tt, origin)?;
                            let (with, without) = without_link(
                                tt,
                                &mut scratch,
                                origin,
                                &link,
                                departures,
                                params,
                                TAU,
                            );
                            Some(Row {
                                origin,
                                link,
                                with: median(&with),
                                without: median(&without),
                            })
                        })
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        for h in handles {
            rows.extend(h.join().expect("worker panicked"));
        }
    });
    rows.sort_by_key(|r| r.origin);

    std::fs::create_dir_all(&job.out)?;
    let mut fields = Vec::new();
    let mut columns: Vec<ArrayRef> = Vec::new();
    let mut number = |name: &str, get: fn(&Row) -> u32| {
        fields.push(Field::new(name, DataType::UInt32, false));
        columns.push(Arc::new(UInt32Array::from_iter_values(
            rows.iter().map(get),
        )));
    };
    number("origin_idx", |r| r.origin);
    number("link_idx", |r| r.link.to);
    number("trips", |r| r.link.trips);
    number("trips_all", |r| r.link.trips_all);
    let mut reach = |name: &str, get: fn(&Row) -> f64| {
        fields.push(Field::new(name, DataType::Float64, false));
        columns.push(Arc::new(Float64Array::from_iter_values(
            rows.iter().map(get),
        )));
    };
    reach("r60", |r| r.with);
    reach("r60_without", |r| r.without);
    write(&job.out.join("alternatives.parquet"), fields, columns)?;
    println!("{} origins, written to {}", rows.len(), job.out.display());
    Ok(())
}
