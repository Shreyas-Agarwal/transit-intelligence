//! `access hubs`: every origin's typical trip to a list of hub places.

use std::fs::File;
use std::path::PathBuf;
use std::sync::Arc;

use access::hubs::{Trip, to_hubs};
use access::{Params, Scratch, Timetable, load};
use anyhow::{Result, bail};
use arrow_array::{ArrayRef, Int32Array, RecordBatch, UInt8Array, UInt32Array};
use arrow_schema::{DataType, Field, Schema};
use parquet::arrow::ArrowWriter;

pub struct Job {
    pub timetable: PathBuf,
    pub out: PathBuf,
    /// `place_idx` of each hub.
    pub hubs: Vec<u32>,
    pub depart: i32,
    pub window: i32,
    pub step: i32,
    pub horizon: i32,
    pub rounds: usize,
    pub threads: usize,
}

/// # Errors
/// If a hub is not a place, the timetable cannot be read or the output cannot be written.
pub fn run(job: &Job) -> Result<()> {
    let (input, _) = load::load(&job.timetable)?;
    let tt = Timetable::build(input);
    if let Some(bad) = job.hubs.iter().find(|&&h| h as usize >= tt.n_places) {
        bail!("{bad} is not a place (there are {})", tt.n_places);
    }
    let hubs: Vec<Vec<u32>> = job
        .hubs
        .iter()
        .map(|&h| {
            (0..tt.n_stations as u32)
                .filter(|&s| tt.place_of[s as usize] == h)
                .collect()
        })
        .collect();
    let departures: Vec<i32> = (0..)
        .map(|i| job.depart + i * job.step)
        .take_while(|d| *d < job.depart + job.window)
        .collect();
    let need = departures.len().div_ceil(2);
    let params = Params {
        max_rounds: job.rounds,
        horizon_s: job.horizon,
        ..Params::default()
    };
    let threads = if job.threads == 0 {
        std::thread::available_parallelism().map_or(1, usize::from)
    } else {
        job.threads
    };
    let origins: Vec<u32> = (0..tt.n_stations as u32).collect();
    let per = origins.len().div_ceil(threads).max(1);
    let mut rows: Vec<(u32, usize, Option<Trip>)> = Vec::new();
    std::thread::scope(|scope| {
        let handles: Vec<_> = origins
            .chunks(per)
            .map(|chunk| {
                let (tt, hubs, departures) = (&tt, &hubs, &departures);
                scope.spawn(move || {
                    let mut scratch = Scratch::new(tt, params.max_rounds);
                    let mut part = Vec::new();
                    for &o in chunk {
                        let trips = to_hubs(tt, &mut scratch, o, departures, params, hubs, need);
                        for (j, trip) in trips.into_iter().enumerate() {
                            part.push((o, j, trip));
                        }
                    }
                    part
                })
            })
            .collect();
        for h in handles {
            rows.extend(h.join().expect("worker panicked"));
        }
    });
    rows.sort_by_key(|r| (r.0, r.1));

    std::fs::create_dir_all(&job.out)?;
    let schema = Arc::new(Schema::new(vec![
        Field::new("origin_idx", DataType::UInt32, false),
        Field::new("hub", DataType::UInt32, false),
        Field::new("seconds", DataType::Int32, true),
        Field::new("changes", DataType::UInt8, true),
    ]));
    let columns: Vec<ArrayRef> = vec![
        Arc::new(UInt32Array::from_iter_values(rows.iter().map(|r| r.0))),
        Arc::new(UInt32Array::from_iter_values(
            rows.iter().map(|r| job.hubs[r.1]),
        )),
        Arc::new(Int32Array::from_iter(
            rows.iter().map(|r| r.2.map(|t| t.seconds)),
        )),
        Arc::new(UInt8Array::from_iter(
            rows.iter().map(|r| r.2.map(|t| t.changes)),
        )),
    ];
    let batch = RecordBatch::try_new(Arc::clone(&schema), columns)?;
    let tmp = job.out.join("hubs.parquet.tmp");
    let mut writer = ArrowWriter::try_new(File::create(&tmp)?, schema, None)?;
    writer.write(&batch)?;
    writer.close()?;
    std::fs::rename(&tmp, job.out.join("hubs.parquet"))?;
    println!(
        "{} origins x {} hubs, {} departures, written to {}",
        origins.len(),
        hubs.len(),
        departures.len(),
        job.out.display()
    );
    Ok(())
}
