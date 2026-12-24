//! `access run`: every origin over a departure window, written as one row per origin and
//! departure.

use std::fs::File;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;

use access::{Params, Scratch, Timetable, Work, disruption, load, profile};
use anyhow::Result;
use arrow_array::{ArrayRef, Int32Array, RecordBatch, UInt32Array};
use arrow_schema::{DataType, Field, Schema};
use parquet::arrow::ArrowWriter;

pub const TAUS: [i32; 3] = [1800, 3600, 5400];

pub struct Job {
    pub timetable: PathBuf,
    pub out: PathBuf,
    pub depart: i32,
    pub window: i32,
    pub step: i32,
    pub every: usize,
    pub rounds: usize,
    pub threads: usize,
    pub modes: u32,
    pub disruption: Option<PathBuf>,
}

struct Row {
    origin: u32,
    depart: i32,
    counts: Vec<u32>,
    reached: u32,
}

/// Per thread: the rows, each origin's typical counts, and how often each place was a typical
/// destination.
struct Part {
    rows: Vec<Row>,
    typical: Vec<(u32, Vec<u32>)>,
    destinations: Vec<Vec<u32>>,
}

fn peak_memory_kb() -> u64 {
    std::fs::read_to_string("/proc/self/status")
        .ok()
        .and_then(|s| {
            s.lines()
                .find(|l| l.starts_with("VmHWM:"))
                .and_then(|l| l.split_whitespace().nth(1).and_then(|v| v.parse().ok()))
        })
        .unwrap_or(0)
}

/// # Errors
/// If the timetable cannot be read or the output cannot be written.
pub fn run(job: &Job) -> Result<()> {
    let started = Instant::now();
    let (input, meta) = load::load(&job.timetable)?;
    let tt = Timetable::build(disruption::disrupted(input, job.disruption.as_deref())?);
    let threads = if job.threads == 0 {
        std::thread::available_parallelism().map_or(1, usize::from)
    } else {
        job.threads
    };
    let departures: Vec<i32> = (0..)
        .map(|i| job.depart + i * job.step)
        .take_while(|d| *d < job.depart + job.window)
        .collect();
    let origins: Vec<u32> = (0..tt.n_stations)
        .step_by(job.every.max(1))
        .map(|s| s as u32)
        .collect();
    let params = Params {
        max_rounds: job.rounds,
        mode_mask: job.modes,
        ..Params::default()
    };
    let per = origins.len().div_ceil(threads);

    let queries_started = Instant::now();
    // A place is a typical destination of an origin if it is reached at no fewer than half of the
    // departures.
    let need = u8::try_from(departures.len().div_ceil(2)).unwrap_or(u8::MAX);
    let mut parts: Vec<Part> = Vec::new();
    std::thread::scope(|scope| {
        let handles: Vec<_> = origins
            .chunks(per.max(1))
            .map(|chunk| {
                let (tt, departures) = (&tt, &departures);
                scope.spawn(move || {
                    let mut scratch = Scratch::new(tt, params.max_rounds);
                    let mut work = Work::new(tt, TAUS.len());
                    let mut part = Part {
                        rows: Vec::new(),
                        typical: Vec::new(),
                        destinations: vec![vec![0u32; tt.n_places]; TAUS.len()],
                    };
                    for &o in chunk {
                        let p = profile(
                            tt,
                            &mut scratch,
                            &mut work,
                            o,
                            departures,
                            params,
                            &TAUS,
                            need,
                        );
                        for (d, &depart) in departures.iter().enumerate() {
                            part.rows.push(Row {
                                origin: o,
                                depart,
                                counts: p.counts[d].clone(),
                                reached: p.reached[d],
                            });
                        }
                        part.typical
                            .push((o, p.typical.iter().map(|l| l.len() as u32).collect()));
                        for (i, places) in p.typical.iter().enumerate() {
                            for &place in places {
                                part.destinations[i][place as usize] += 1;
                            }
                        }
                    }
                    part
                })
            })
            .collect();
        for h in handles {
            parts.push(h.join().expect("worker panicked"));
        }
    });
    let mut rows: Vec<Row> = Vec::with_capacity(origins.len() * departures.len());
    let mut typical: Vec<(u32, Vec<u32>)> = Vec::with_capacity(origins.len());
    let mut destinations = vec![vec![0u32; tt.n_places]; TAUS.len()];
    for part in parts {
        rows.extend(part.rows);
        typical.extend(part.typical);
        for (total, add) in destinations.iter_mut().zip(part.destinations) {
            for (t, a) in total.iter_mut().zip(add) {
                *t += a;
            }
        }
    }
    typical.sort_by_key(|t| t.0);
    let queries_took = queries_started.elapsed();
    rows.sort_by_key(|r| (r.origin, r.depart));

    std::fs::create_dir_all(&job.out)?;
    let mut fields = vec![
        Field::new("origin_idx", DataType::UInt32, false),
        Field::new("depart_secs", DataType::Int32, false),
        Field::new("stations_reached", DataType::UInt32, false),
    ];
    for tau in TAUS {
        fields.push(Field::new(
            format!("r{}", tau / 60),
            DataType::UInt32,
            false,
        ));
    }
    let schema = Arc::new(Schema::new(fields));
    let mut columns: Vec<ArrayRef> = vec![
        Arc::new(UInt32Array::from_iter_values(rows.iter().map(|r| r.origin))),
        Arc::new(Int32Array::from_iter_values(rows.iter().map(|r| r.depart))),
        Arc::new(UInt32Array::from_iter_values(
            rows.iter().map(|r| r.reached),
        )),
    ];
    for i in 0..TAUS.len() {
        columns.push(Arc::new(UInt32Array::from_iter_values(
            rows.iter().map(|r| r.counts[i]),
        )));
    }
    let batch = RecordBatch::try_new(Arc::clone(&schema), columns)?;
    let tmp = job.out.join("samples.parquet.tmp");
    let mut writer = ArrowWriter::try_new(File::create(&tmp)?, schema, None)?;
    writer.write(&batch)?;
    writer.close()?;
    std::fs::rename(&tmp, job.out.join("samples.parquet"))?;

    let mut fields = vec![Field::new("origin_idx", DataType::UInt32, false)];
    for tau in TAUS {
        fields.push(Field::new(
            format!("typical{}", tau / 60),
            DataType::UInt32,
            false,
        ));
    }
    let mut columns: Vec<ArrayRef> = vec![Arc::new(UInt32Array::from_iter_values(
        typical.iter().map(|t| t.0),
    ))];
    for i in 0..TAUS.len() {
        columns.push(Arc::new(UInt32Array::from_iter_values(
            typical.iter().map(|t| t.1[i]),
        )));
    }
    write_table(&job.out.join("typical.parquet"), fields, columns)?;

    let mut fields = vec![Field::new("place_idx", DataType::UInt32, false)];
    for tau in TAUS {
        fields.push(Field::new(
            format!("a{}", tau / 60),
            DataType::UInt32,
            false,
        ));
    }
    let mut columns: Vec<ArrayRef> = vec![Arc::new(UInt32Array::from_iter_values(
        0..tt.n_places as u32,
    ))];
    for counts in &destinations {
        columns.push(Arc::new(UInt32Array::from_iter_values(
            counts.iter().copied(),
        )));
    }
    write_table(&job.out.join("destinations.parquet"), fields, columns)?;

    let diagnostics = serde_json::json!({
        "snapshot": meta.snapshot,
        "date": meta.date,
        "depart_secs": job.depart,
        "window_secs": job.window,
        "step_secs": job.step,
        "departures": departures.len(),
        "origins": origins.len(),
        "queries": rows.len(),
        "typical_need": need,
        "rounds": job.rounds,
        "mode_mask": job.modes,
        "threads": threads,
        "stations": tt.n_stations,
        "places": tt.n_places,
        "routes": tt.routes.len(),
        "trips": tt.n_trips,
        "query_seconds": queries_took.as_secs_f64(),
        "total_seconds": started.elapsed().as_secs_f64(),
        "peak_memory_mb": peak_memory_kb() / 1024,
    });
    std::fs::write(
        job.out.join("diagnostics.json"),
        serde_json::to_string_pretty(&diagnostics)? + "\n",
    )?;
    println!("{}", serde_json::to_string_pretty(&diagnostics)?);
    Ok(())
}

fn write_table(path: &std::path::Path, fields: Vec<Field>, columns: Vec<ArrayRef>) -> Result<()> {
    let schema = Arc::new(Schema::new(fields));
    let batch = RecordBatch::try_new(Arc::clone(&schema), columns)?;
    let tmp = path.with_extension("parquet.tmp");
    let mut writer = ArrowWriter::try_new(File::create(&tmp)?, schema, None)?;
    writer.write(&batch)?;
    writer.close()?;
    std::fs::rename(&tmp, path)?;
    Ok(())
}
