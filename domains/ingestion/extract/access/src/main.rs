//! `access`: earliest-arrival routing on a timetable folder: `spike` (timing), `journey` (one
//! journey, leg by leg) and `run` (every origin over a departure window).

#![forbid(unsafe_code)]

mod alternatives_run;
mod compare_run;
mod hubs_run;
mod modes_run;
mod run;

use std::path::PathBuf;
use std::time::Instant;

use anyhow::Result;
use clap::{Parser, Subcommand};

use access::raptor::{Via, journey, places_within, query, reach_by_place};
use access::{Params, Scratch, Timetable, disruption, load};

#[derive(Parser)]
#[command(about = "Reachability by earliest-arrival routing")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Time queries from evenly spread origins and report R(30), R(60), R(90).
    Spike {
        /// A folder written by `ingestion.transform.access_bundle`.
        timetable: PathBuf,
        #[arg(long, default_value_t = 200)]
        origins: usize,
        /// Departure time, seconds from 00:00.
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 5400)]
        horizon: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 1)]
        threads: usize,
    },
    /// Run every origin (or a sample) over a departure window and write the counts.
    Run {
        timetable: PathBuf,
        /// Folder for `samples.parquet` and `diagnostics.json`.
        #[arg(long)]
        out: PathBuf,
        /// First departure, seconds from 00:00.
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        /// Departures from `depart` to `depart + window` (exclusive), every `step`.
        #[arg(long, default_value_t = 1800)]
        window: i32,
        #[arg(long, default_value_t = 300)]
        step: i32,
        /// Every n-th station only (1 = all).
        #[arg(long, default_value_t = 1)]
        every: usize,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 0)]
        threads: usize,
        /// Modes that may be ridden, as a bit mask over `meta.json` modes (default: all).
        #[arg(long, default_value_t = u32::MAX)]
        modes: u32,
        /// What is taken out of the timetable (`disruption.json`).
        #[arg(long)]
        disruption: Option<PathBuf>,
    },
    /// What disruptions do to the journeys of the window. Into the folder of each: per origin, R
    /// with and without it, the journeys lost and diverted (`origins.parquet`); the extra time
    /// (`extra.parquet`); and the links and changes of the diverted journeys (`links.parquet`,
    /// `changes.parquet`).
    Compare {
        timetable: PathBuf,
        /// Folders that each hold a `disruption.json`. Each takes some 60 MB.
        disruptions: Vec<PathBuf>,
        /// Also write how often the undisturbed journeys change at each station, to this file.
        #[arg(long)]
        changes: Option<PathBuf>,
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 1800)]
        window: i32,
        #[arg(long, default_value_t = 300)]
        step: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 0)]
        threads: usize,
    },
    /// Per origin, R(60) when the link most trips use at that station is closed
    /// (`alternatives.parquet`).
    Alternatives {
        timetable: PathBuf,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 1800)]
        window: i32,
        #[arg(long, default_value_t = 300)]
        step: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 0)]
        threads: usize,
    },
    /// H3 cells: the cell of each station, and the cells that cover a box, with their outlines.
    Hexes {
        /// `stations.parquet` of a timetable folder.
        stations: PathBuf,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 7)]
        resolution: u8,
        /// `min_lat,max_lat,min_lon,max_lon`.
        #[arg(long, value_delimiter = ',', default_values_t = [45.7, 47.9, 5.9, 10.6])]
        bbox: Vec<f64>,
    },
    /// Every origin's typical trip (median seconds and changes over a departure window) to some
    /// hub places, written to `hubs.parquet`.
    Hubs {
        timetable: PathBuf,
        #[arg(long)]
        out: PathBuf,
        /// `place_idx` of each hub, comma separated.
        #[arg(long, value_delimiter = ',', required = true)]
        hubs: Vec<u32>,
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 1800)]
        window: i32,
        #[arg(long, default_value_t = 300)]
        step: i32,
        /// How long after leaving a hub may be reached, in seconds.
        #[arg(long, default_value_t = 14_400)]
        horizon: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 0)]
        threads: usize,
    },
    /// Per origin, the modes its earliest journeys use and its time to the nearest rail station
    /// (`journeys.parquet`); and the places where journeys switch mode (`switches.parquet`).
    Modes {
        timetable: PathBuf,
        #[arg(long)]
        out: PathBuf,
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 1800)]
        window: i32,
        #[arg(long, default_value_t = 300)]
        step: i32,
        /// Journeys of at most this many seconds are counted.
        #[arg(long, default_value_t = 3600)]
        limit: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 0)]
        threads: usize,
    },
    /// Keep the timetable in memory and answer origins read from standard input, one per line
    /// (`station_idx`, optionally followed by a departure in seconds and then by the modes that
    /// may be ridden, as a bit mask over the timetable's modes), with one JSON line each:
    /// the destination places reached within the horizon and the seconds each took.
    Serve {
        timetable: PathBuf,
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 5400)]
        horizon: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        /// What is taken out of the timetable (`disruption.json`).
        #[arg(long)]
        disruption: Option<PathBuf>,
    },
    /// Print the earliest journey between two stations as one JSON object per leg.
    Journey {
        timetable: PathBuf,
        /// `station_idx` of the origin and the target, as in `stations.parquet`.
        #[arg(long)]
        from: u32,
        #[arg(long)]
        to: u32,
        /// Departure time, seconds from 00:00.
        #[arg(long, default_value_t = 43_200)]
        depart: i32,
        #[arg(long, default_value_t = 6)]
        rounds: usize,
        #[arg(long, default_value_t = 20_000)]
        horizon: i32,
        /// What is taken out of the timetable (`disruption.json`).
        #[arg(long)]
        disruption: Option<PathBuf>,
    },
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

fn spike(
    timetable: &std::path::Path,
    origins: usize,
    depart: i32,
    horizon: i32,
    rounds: usize,
    threads: usize,
) -> Result<()> {
    let started = Instant::now();
    let (input, meta) = load::load(timetable)?;
    let loaded = started.elapsed();
    let tt = Timetable::build(input);
    println!(
        "{} {}: {} stations, {} places, {} routes ({} before splitting), {} trips; load {:.1?}, build {:.1?}, peak {} MB",
        meta.snapshot,
        meta.date,
        tt.n_stations,
        tt.n_places,
        tt.routes.len(),
        meta.routes,
        tt.n_trips,
        loaded,
        started.elapsed() - loaded,
        peak_memory_kb() / 1024
    );

    let step = (tt.n_stations / origins.max(1)).max(1);
    let chosen: Vec<u32> = (0..tt.n_stations).step_by(step).map(|s| s as u32).collect();
    let params = Params {
        max_rounds: rounds,
        horizon_s: horizon,
        ..Params::default()
    };
    let per = chosen.len().div_ceil(threads.max(1));
    let begun = Instant::now();
    let mut times_us: Vec<u128> = Vec::new();
    let mut r60: Vec<u32> = Vec::new();
    let mut r30: Vec<u32> = Vec::new();
    let mut r90: Vec<u32> = Vec::new();
    std::thread::scope(|scope| {
        let handles: Vec<_> = chosen
            .chunks(per)
            .map(|part| {
                let tt = &tt;
                scope.spawn(move || {
                    let mut scratch = Scratch::new(tt, rounds);
                    let mut places = Vec::new();
                    let mut out = Vec::new();
                    for &o in part {
                        let t = Instant::now();
                        query(tt, &mut scratch, o, depart, params);
                        let counts = reach_by_place(
                            tt,
                            &scratch,
                            o,
                            depart,
                            &[1800, 3600, 5400],
                            &mut places,
                        );
                        out.push((t.elapsed().as_micros(), counts));
                    }
                    out
                })
            })
            .collect();
        for h in handles {
            for (us, c) in h.join().expect("worker panicked") {
                times_us.push(us);
                r30.push(c[0]);
                r60.push(c[1]);
                r90.push(c[2]);
            }
        }
    });
    let wall = begun.elapsed();
    times_us.sort_unstable();
    let n = times_us.len();
    let mean = times_us.iter().sum::<u128>() as f64 / n as f64 / 1000.0;
    let med = |v: &mut Vec<u32>| {
        v.sort_unstable();
        v[v.len() / 2]
    };
    println!(
        "{n} queries on {threads} thread(s): wall {wall:.1?}; per query mean {mean:.1} ms, median {:.1} ms, p95 {:.1} ms, max {:.1} ms",
        times_us[n / 2] as f64 / 1000.0,
        times_us[n * 95 / 100] as f64 / 1000.0,
        times_us[n - 1] as f64 / 1000.0
    );
    println!(
        "median places reached in 30/60/90 min: {} / {} / {}; peak {} MB",
        med(&mut r30),
        med(&mut r60),
        med(&mut r90),
        peak_memory_kb() / 1024
    );
    Ok(())
}

fn journey_command(
    timetable: &std::path::Path,
    from: u32,
    to: u32,
    depart: i32,
    rounds: usize,
    horizon: i32,
    taken_out: Option<&std::path::Path>,
) -> Result<()> {
    let (input, _) = load::load(timetable)?;
    let tt = Timetable::build(disruption::disrupted(input, taken_out)?);
    let mut scratch = Scratch::new(&tt, rounds);
    let params = Params {
        max_rounds: rounds,
        horizon_s: horizon,
        ..Params::default()
    };
    query(&tt, &mut scratch, from, depart, params);
    let Some(legs) = journey(&tt, &scratch, from, to) else {
        println!("{}", serde_json::json!({ "reached": false }));
        return Ok(());
    };
    println!(
        "{}",
        serde_json::json!({ "reached": true, "arrival": scratch.arrival(to), "vehicles": scratch.vehicles(to) })
    );
    for leg in legs {
        let kind = match leg.via {
            Via::Ride { .. } => "ride",
            _ => "walk",
        };
        let mode = leg.mode.map(|m| tt.modes[usize::from(m)].clone());
        println!(
            "{}",
            serde_json::json!({
                "kind": kind, "mode": mode, "from": leg.from, "to": leg.to,
                "depart": leg.depart, "arrive": leg.arrive
            })
        );
    }
    Ok(())
}

fn serve(
    timetable: &std::path::Path,
    depart: i32,
    horizon: i32,
    rounds: usize,
    taken_out: Option<&std::path::Path>,
) -> Result<()> {
    use std::io::{BufRead, Write};
    let (input, _) = load::load(timetable)?;
    let tt = Timetable::build(disruption::disrupted(input, taken_out)?);
    let mut scratch = Scratch::new(&tt, rounds);
    let params = Params {
        max_rounds: rounds,
        horizon_s: horizon,
        ..Params::default()
    };
    let mut best = Vec::new();
    let mut out = std::io::stdout().lock();
    // Said once the timetable is ready, so the caller knows when to ask.
    writeln!(
        out,
        "{}",
        serde_json::json!({ "ready": true, "stations": tt.n_stations })
    )?;
    out.flush()?;
    for line in std::io::stdin().lock().lines() {
        let line = line?;
        let mut words = line.split_whitespace();
        let origin = words.next().and_then(|w| w.parse::<u32>().ok());
        let at = words
            .next()
            .and_then(|w| w.parse::<i32>().ok())
            .unwrap_or(depart);
        let ridden = Params {
            mode_mask: words
                .next()
                .and_then(|w| w.parse::<u32>().ok())
                .unwrap_or(u32::MAX),
            ..params
        };
        let answer = match origin {
            Some(o) if (o as usize) < tt.n_stations => {
                query(&tt, &mut scratch, o, at, ridden);
                let places = places_within(&tt, &scratch, o, at, horizon, &mut best);
                serde_json::json!({ "station": o, "depart": at, "places": places })
            }
            _ => serde_json::json!({ "error": "unknown station" }),
        };
        writeln!(out, "{answer}")?;
        out.flush()?;
    }
    Ok(())
}

fn main() -> Result<()> {
    match Cli::parse().command {
        Command::Spike {
            timetable,
            origins,
            depart,
            horizon,
            rounds,
            threads,
        } => spike(&timetable, origins, depart, horizon, rounds, threads),
        Command::Hubs {
            timetable,
            out,
            hubs,
            depart,
            window,
            step,
            horizon,
            rounds,
            threads,
        } => hubs_run::run(&hubs_run::Job {
            timetable,
            out,
            hubs,
            depart,
            window,
            step,
            horizon,
            rounds,
            threads,
        }),
        Command::Modes {
            timetable,
            out,
            depart,
            window,
            step,
            limit,
            rounds,
            threads,
        } => modes_run::run(&modes_run::Job {
            timetable,
            out,
            depart,
            window,
            step,
            limit,
            rounds,
            threads,
        }),
        Command::Serve {
            timetable,
            depart,
            horizon,
            rounds,
            disruption,
        } => serve(&timetable, depart, horizon, rounds, disruption.as_deref()),
        Command::Compare {
            timetable,
            disruptions,
            changes,
            depart,
            window,
            step,
            rounds,
            threads,
        } => compare_run::run(&compare_run::Job {
            timetable,
            disruptions,
            changes,
            depart,
            window,
            step,
            rounds,
            threads,
        }),
        Command::Alternatives {
            timetable,
            out,
            depart,
            window,
            step,
            rounds,
            threads,
        } => alternatives_run::run(&alternatives_run::Job {
            timetable,
            out,
            depart,
            window,
            step,
            rounds,
            threads,
        }),
        Command::Run {
            timetable,
            out,
            depart,
            window,
            step,
            every,
            rounds,
            threads,
            modes,
            disruption,
        } => run::run(&run::Job {
            timetable,
            out,
            depart,
            window,
            step,
            every,
            rounds,
            threads,
            modes,
            disruption,
        }),
        Command::Hexes {
            stations,
            out,
            resolution,
            bbox,
        } => {
            let bbox: [f64; 4] = bbox
                .try_into()
                .map_err(|_| anyhow::anyhow!("--bbox takes four numbers"))?;
            access::hexes::run(&access::hexes::Job {
                stations: &stations,
                resolution,
                bbox,
                out: &out,
            })
        }
        Command::Journey {
            timetable,
            from,
            to,
            depart,
            rounds,
            horizon,
            disruption,
        } => journey_command(
            &timetable,
            from,
            to,
            depart,
            rounds,
            horizon,
            disruption.as_deref(),
        ),
    }
}
