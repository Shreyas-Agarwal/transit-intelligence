//! `access compare`: the journeys of the country with and without each of some disruptions.
//!
//! Each disruption is a folder with a `disruption.json`; what it does is written next to it.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use access::alternatives::median;
use access::compare::{Compared, Scenario, Totals, compare};
use access::disruption::Disruption;
use access::{Params, Scratch, Timetable, load};
use anyhow::Result;
use arrow_array::{ArrayRef, Float64Array, StringArray, UInt32Array, UInt64Array};
use arrow_schema::{DataType, Field};

use crate::modes_run::write;
use crate::run::TAUS;

pub struct Job {
    pub timetable: PathBuf,
    pub disruptions: Vec<PathBuf>,
    pub changes: Option<PathBuf>,
    pub depart: i32,
    pub window: i32,
    pub step: i32,
    pub rounds: usize,
    pub threads: usize,
}

type Row = (u32, Compared);

/// # Errors
/// If the timetable or a disruption cannot be read, or the output cannot be written.
pub fn run(job: &Job) -> Result<()> {
    let (input, _) = load::load(&job.timetable)?;
    let scenarios: Vec<Scenario> = job
        .disruptions
        .iter()
        .map(|folder| {
            let taken_out = Disruption::read(&folder.join("disruption.json"))?;
            Ok(Scenario {
                after: Timetable::build(taken_out.apply(input.clone())?),
                cancelled: taken_out.cancelled_trips()?,
            })
        })
        .collect::<Result<_>>()?;
    let tt = Timetable::build(input);
    let departures: Vec<i32> = (0..)
        .map(|i| job.depart + i * job.step)
        .take_while(|d| *d < job.depart + job.window)
        .collect();
    let params = Params {
        max_rounds: job.rounds,
        horizon_s: TAUS[TAUS.len() - 1],
        ..Params::default()
    };
    let threads = if job.threads == 0 {
        std::thread::available_parallelism().map_or(1, usize::from)
    } else {
        job.threads
    };
    // The figures describe the country, so only journeys that start in it count.
    let origins: Vec<u32> = (0..tt.n_stations as u32)
        .filter(|&s| tt.place_dest[tt.place_of[s as usize] as usize])
        .collect();
    let mut rows: Vec<Row> = Vec::with_capacity(origins.len());
    let mut totals = vec![Totals::default(); scenarios.len()];
    let mut changes = vec![0u64; tt.n_stations];
    // Neighbouring stations are touched by the same disruptions, so threads take small chunks.
    let next = std::sync::atomic::AtomicUsize::new(0);
    std::thread::scope(|scope| {
        let handles: Vec<_> = (0..threads)
            .map(|_| {
                let (tt, scenarios, departures, origins, next) =
                    (&tt, &scenarios, &departures, &origins, &next);
                scope.spawn(move || {
                    let mut scratch = (Scratch::new(tt, job.rounds), Scratch::new(tt, job.rounds));
                    let mut found = vec![Totals::default(); scenarios.len()];
                    let mut changed = vec![0u64; tt.n_stations];
                    let mut part: Vec<Row> = Vec::new();
                    loop {
                        let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                        let Some(&o) = origins.get(i) else { break };
                        let compared = compare(
                            tt,
                            scenarios,
                            &mut scratch,
                            o,
                            departures,
                            params,
                            &TAUS,
                            &mut found,
                            job.changes.is_some().then_some(&mut changed),
                        );
                        part.push((o, compared));
                    }
                    (part, found, changed)
                })
            })
            .collect();
        for h in handles {
            let (part, found, changed) = h.join().expect("worker panicked");
            rows.extend(part);
            for (to, from) in totals.iter_mut().zip(found) {
                to.add(from);
            }
            for (to, n) in changes.iter_mut().zip(changed) {
                *to += n;
            }
        }
    });
    rows.sort_by_key(|r| r.0);

    let journeys: u64 = rows.iter().map(|r| u64::from(r.1.journeys)).sum();
    println!("{} origins, {journeys} journeys", rows.len());
    if let Some(path) = &job.changes {
        write(
            path,
            vec![
                Field::new("station_idx", DataType::UInt32, false),
                Field::new("changes", DataType::UInt64, false),
            ],
            vec![
                Arc::new(UInt32Array::from_iter_values(0..tt.n_stations as u32)),
                Arc::new(UInt64Array::from(changes)),
            ],
        )?;
    }
    for (i, folder) in job.disruptions.iter().enumerate() {
        write_origins(folder, &rows, i)?;
        write_totals(folder, &tt, &totals[i])?;
        let sum = |get: fn(&access::compare::Effect) -> u32| -> u64 {
            rows.iter().map(|r| u64::from(get(&r.1.effects[i]))).sum()
        };
        println!(
            "{}: {} lost, {} diverted",
            folder.display(),
            sum(|e| e.lost),
            sum(|e| e.diverted)
        );
    }
    Ok(())
}

fn write_origins(folder: &Path, rows: &[Row], i: usize) -> Result<()> {
    let mut fields = Vec::new();
    let mut columns: Vec<ArrayRef> = Vec::new();
    let mut number = |name: &str, get: &dyn Fn(&Row) -> u32| {
        fields.push(Field::new(name, DataType::UInt32, false));
        columns.push(Arc::new(UInt32Array::from_iter_values(
            rows.iter().map(get),
        )));
    };
    number("origin_idx", &|r| r.0);
    number("journeys", &|r| r.1.journeys);
    number("lost", &|r| r.1.effects[i].lost);
    number("diverted", &|r| r.1.effects[i].diverted);
    number("later", &|r| r.1.effects[i].later);
    fields.push(Field::new("extra_s", DataType::UInt64, false));
    columns.push(Arc::new(UInt64Array::from_iter_values(
        rows.iter().map(|r| r.1.effects[i].extra_s),
    )));
    for (t, tau) in TAUS.iter().enumerate() {
        let mut reach = |name: String, get: &dyn Fn(&Compared) -> &Vec<Vec<u32>>| {
            fields.push(Field::new(name, DataType::Float64, false));
            columns.push(Arc::new(Float64Array::from_iter_values(rows.iter().map(
                |r| median(&get(&r.1).iter().map(|d| d[t]).collect::<Vec<_>>()),
            ))));
        };
        reach(format!("r{}", tau / 60), &|c| &c.before);
        reach(format!("r{}_after", tau / 60), &|c| &c.effects[i].after);
    }
    write(&folder.join("origins.parquet"), fields, columns)
}

fn write_totals(folder: &Path, tt: &Timetable, totals: &Totals) -> Result<()> {
    let u32s = |v: Vec<u32>| -> ArrayRef { Arc::new(UInt32Array::from(v)) };
    let u64s = |v: Vec<u64>| -> ArrayRef { Arc::new(UInt64Array::from(v)) };
    let id = |name: &str| Field::new(name, DataType::UInt32, false);
    let n = |name: &str| Field::new(name, DataType::UInt64, false);

    write(
        &folder.join("extra.parquet"),
        vec![id("minutes"), n("journeys")],
        vec![
            u32s((0..totals.extra.len() as u32).collect()),
            u64s(totals.extra.clone()),
        ],
    )?;
    let mut links: Vec<_> = totals.links.iter().collect();
    links.sort_unstable_by_key(|l| l.0);
    write(
        &folder.join("links.parquet"),
        vec![
            id("a_idx"),
            id("b_idx"),
            Field::new("mode", DataType::Utf8, false),
            n("before"),
            n("after"),
        ],
        vec![
            u32s(links.iter().map(|l| l.0.0).collect()),
            u32s(links.iter().map(|l| l.0.1).collect()),
            Arc::new(StringArray::from_iter_values(
                links.iter().map(|l| tt.modes[usize::from(l.0.2)].as_str()),
            )),
            u64s(links.iter().map(|l| l.1.before).collect()),
            u64s(links.iter().map(|l| l.1.after).collect()),
        ],
    )?;
    let mut changes: Vec<_> = totals.changes.iter().collect();
    changes.sort_unstable_by_key(|c| c.0);
    write(
        &folder.join("changes.parquet"),
        vec![id("station_idx"), n("before"), n("after")],
        vec![
            u32s(changes.iter().map(|c| *c.0).collect()),
            u64s(changes.iter().map(|c| c.1.before).collect()),
            u64s(changes.iter().map(|c| c.1.after).collect()),
        ],
    )
}
