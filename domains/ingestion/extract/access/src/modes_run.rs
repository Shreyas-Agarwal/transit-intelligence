//! `access modes`: per origin, the modes its journeys use and its time to the railway; and the
//! places where journeys switch mode.

use std::fs::File;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use access::modes::{Mix, Named, Switches, mix, rail_stations, to_rail};
use access::{Params, Scratch, Timetable, load};
use anyhow::{Context, Result};
use arrow_array::{ArrayRef, Int32Array, RecordBatch, StringArray, UInt32Array, UInt64Array};
use arrow_schema::{DataType, Field, Schema};
use parquet::arrow::ArrowWriter;

pub struct Job {
    pub timetable: PathBuf,
    pub out: PathBuf,
    pub depart: i32,
    pub window: i32,
    pub step: i32,
    /// Journeys longer than this are not counted, seconds.
    pub limit: i32,
    pub rounds: usize,
    pub threads: usize,
}

struct Row {
    origin: u32,
    mix: Mix,
    /// Seconds to the nearest rail station by any mode, by bus and on foot, and on foot alone.
    rail_any: Option<i32>,
    rail_bus: Option<i32>,
    rail_walk: Option<i32>,
}

/// # Errors
/// If the timetable cannot be read, has no rail or bus, or the output cannot be written.
pub fn run(job: &Job) -> Result<()> {
    let (input, _) = load::load(&job.timetable)?;
    let tt = Timetable::build(input);
    let named = Named::of(&tt).context("the timetable has no rail or no bus")?;
    let rail = rail_stations(&tt, named.rail);
    let departures: Vec<i32> = (0..)
        .map(|i| job.depart + i * job.step)
        .take_while(|d| *d < job.depart + job.window)
        .collect();
    let need = departures.len().div_ceil(2);
    let any = Params {
        max_rounds: job.rounds,
        horizon_s: job.limit,
        ..Params::default()
    };
    let bus = Params {
        mode_mask: 1 << named.bus,
        ..any
    };
    let walk = Params {
        max_rounds: 0,
        ..any
    };
    let threads = if job.threads == 0 {
        std::thread::available_parallelism().map_or(1, usize::from)
    } else {
        job.threads
    };
    let origins: Vec<u32> = (0..tt.n_stations as u32).collect();
    let per = origins.len().div_ceil(threads).max(1);
    let mut rows: Vec<Row> = Vec::with_capacity(origins.len());
    let mut switches = Switches::new();
    std::thread::scope(|scope| {
        let handles: Vec<_> = origins
            .chunks(per)
            .map(|chunk| {
                let (tt, rail, departures) = (&tt, &rail, &departures);
                scope.spawn(move || {
                    let mut scratch = Scratch::new(tt, job.rounds);
                    let mut found = Switches::new();
                    let mut part = Vec::with_capacity(chunk.len());
                    for &o in chunk {
                        // Switches describe the country: only journeys that start in it count.
                        let inside = tt.place_dest[tt.place_of[o as usize] as usize];
                        let mix = mix(
                            tt,
                            &mut scratch,
                            o,
                            departures,
                            any,
                            job.limit,
                            named,
                            inside.then_some(&mut found),
                        );
                        let mut rail_by =
                            |params| to_rail(tt, &mut scratch, o, departures, params, rail, need);
                        part.push(Row {
                            origin: o,
                            mix,
                            rail_any: rail_by(any),
                            rail_bus: rail_by(bus),
                            rail_walk: rail_by(walk),
                        });
                    }
                    (part, found)
                })
            })
            .collect();
        for h in handles {
            let (part, found) = h.join().expect("worker panicked");
            rows.extend(part);
            for (key, n) in found {
                *switches.entry(key).or_default() += n;
            }
        }
    });
    rows.sort_by_key(|r| r.origin);

    std::fs::create_dir_all(&job.out)?;
    write_origins(&job.out.join("journeys.parquet"), &tt, &rows)?;
    write_switches(&job.out.join("switches.parquet"), &tt, &switches)?;
    println!(
        "{} origins, {} journeys, {} kinds of switch, written to {}",
        rows.len(),
        rows.iter().map(|r| u64::from(r.mix.journeys)).sum::<u64>(),
        switches.len(),
        job.out.display()
    );
    Ok(())
}

fn write_origins(path: &Path, tt: &Timetable, rows: &[Row]) -> Result<()> {
    let mut fields = Vec::new();
    let mut columns: Vec<ArrayRef> = Vec::new();
    let mut number = |name: String, values: Vec<u32>| {
        fields.push(Field::new(name, DataType::UInt32, false));
        columns.push(Arc::new(UInt32Array::from(values)));
    };
    let of = |get: fn(&Row) -> u32| rows.iter().map(get).collect::<Vec<u32>>();
    number("origin_idx".into(), of(|r| r.origin));
    number("journeys".into(), of(|r| r.mix.journeys));
    number("multimodal".into(), of(|r| r.mix.multimodal));
    number("with_rail".into(), of(|r| r.mix.with_rail));
    number("bus_then_rail".into(), of(|r| r.mix.bus_then_rail));
    for (m, name) in tt.modes.iter().enumerate() {
        number(
            format!("uses_{name}"),
            rows.iter().map(|r| r.mix.uses[m]).collect(),
        );
    }
    let mut seconds = |name: &str, get: fn(&Row) -> Option<i32>| {
        fields.push(Field::new(name, DataType::Int32, true));
        columns.push(Arc::new(Int32Array::from_iter(rows.iter().map(get))));
    };
    seconds("rail_any_s", |r| r.rail_any);
    seconds("rail_bus_s", |r| r.rail_bus);
    seconds("rail_walk_s", |r| r.rail_walk);
    write(path, fields, columns)
}

fn write_switches(path: &Path, tt: &Timetable, switches: &Switches) -> Result<()> {
    let name = |m: u8| tt.modes[usize::from(m)].as_str();
    write(
        path,
        vec![
            Field::new("place_idx", DataType::UInt32, false),
            Field::new("left", DataType::Utf8, false),
            Field::new("boarded", DataType::Utf8, false),
            Field::new("switches", DataType::UInt64, false),
        ],
        vec![
            Arc::new(UInt32Array::from_iter_values(switches.keys().map(|k| k.0))),
            Arc::new(StringArray::from_iter_values(
                switches.keys().map(|k| name(k.1)),
            )),
            Arc::new(StringArray::from_iter_values(
                switches.keys().map(|k| name(k.2)),
            )),
            Arc::new(UInt64Array::from_iter_values(switches.values().copied())),
        ],
    )
}

pub fn write(path: &Path, fields: Vec<Field>, columns: Vec<ArrayRef>) -> Result<()> {
    let schema = Arc::new(Schema::new(fields));
    let batch = RecordBatch::try_new(Arc::clone(&schema), columns)?;
    let tmp = path.with_extension("parquet.tmp");
    let mut writer = ArrowWriter::try_new(File::create(&tmp)?, schema, None)?;
    writer.write(&batch)?;
    writer.close()?;
    std::fs::rename(&tmp, path)?;
    Ok(())
}
