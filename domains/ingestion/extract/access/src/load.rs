//! Reads the folder `access_bundle.py` writes for one service date.

use std::collections::HashMap;
use std::fs::File;
use std::path::Path;
use std::sync::Arc;

use anyhow::{Context, Result, anyhow, bail};
use arrow_array::RecordBatch;
use arrow_array::cast::AsArray;
use arrow_array::types::{Float64Type, Int32Type, Int64Type, UInt8Type, UInt32Type};
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
use serde::Deserialize;

use crate::timetable::{Input, TripIn};

#[derive(Debug, Deserialize)]
pub struct Meta {
    pub snapshot: String,
    pub date: String,
    pub modes: Vec<String>,
    pub stations: usize,
    pub places: usize,
    pub routes: usize,
    pub trips: usize,
    pub transfers: usize,
}

fn batches(path: &Path) -> Result<Vec<RecordBatch>> {
    let file = File::open(path).with_context(|| format!("opening {}", path.display()))?;
    let reader = ParquetRecordBatchReaderBuilder::try_new(file)?
        .with_batch_size(65_536)
        .build()?;
    reader.map(|b| b.map_err(Into::into)).collect()
}

fn col<'a>(batch: &'a RecordBatch, name: &str) -> Result<&'a arrow_array::ArrayRef> {
    batch
        .column_by_name(name)
        .ok_or_else(|| anyhow!("column {name} is missing"))
}

/// Row `i` of a list column of `Int32`; Polars writes 64-bit offsets, other writers 32-bit.
fn list_value(column: &arrow_array::ArrayRef, i: usize) -> Result<Vec<i32>> {
    let values = if let Some(list) = column.as_list_opt::<i64>() {
        list.value(i)
    } else if let Some(list) = column.as_list_opt::<i32>() {
        list.value(i)
    } else {
        bail!("expected a list column, found {}", column.data_type());
    };
    Ok(values.as_primitive::<Int32Type>().values().to_vec())
}

/// Loads `dir` (a timetable folder) into the raw input of [`crate::Timetable::build`].
///
/// # Errors
/// If a file is missing or has other columns or types than `access_bundle.py` writes.
pub fn load(dir: &Path) -> Result<(Input, Meta)> {
    let meta: Meta = serde_json::from_str(&std::fs::read_to_string(dir.join("meta.json"))?)?;

    let mut input = Input {
        modes: meta.modes.clone(),
        ..Input::default()
    };
    for batch in batches(&dir.join("stations.parquet"))? {
        let idx = col(&batch, "station_idx")?.as_primitive::<UInt32Type>();
        let place = col(&batch, "place_idx")?.as_primitive::<UInt32Type>();
        let lat = col(&batch, "lat")?.as_primitive::<Float64Type>();
        let lon = col(&batch, "lon")?.as_primitive::<Float64Type>();
        let dest = col(&batch, "dest")?.as_boolean();
        for i in 0..batch.num_rows() {
            if idx.value(i) as usize != input.place_of.len() {
                bail!("stations.parquet is not in station_idx order");
            }
            input.place_of.push(place.value(i));
            let p = place.value(i) as usize;
            if input.place_dest.len() <= p {
                input.place_dest.resize(p + 1, false);
            }
            input.place_dest[p] = dest.value(i);
            input.lat.push(lat.value(i));
            input.lon.push(lon.value(i));
        }
    }

    let mut stops: HashMap<i64, Vec<(i32, u32)>> = HashMap::new();
    for batch in batches(&dir.join("routes.parquet"))? {
        let key = col(&batch, "route_key")?.as_primitive::<Int64Type>();
        let pos = col(&batch, "position")?.as_primitive::<Int32Type>();
        let station = col(&batch, "station_idx")?.as_primitive::<UInt32Type>();
        for i in 0..batch.num_rows() {
            stops
                .entry(key.value(i))
                .or_default()
                .push((pos.value(i), station.value(i)));
        }
    }
    let routes: HashMap<i64, Arc<Vec<u32>>> = stops
        .into_iter()
        .map(|(k, mut v)| {
            v.sort_unstable();
            (k, Arc::new(v.into_iter().map(|(_, s)| s).collect()))
        })
        .collect();

    for batch in batches(&dir.join("trips.parquet"))? {
        let key = col(&batch, "route_key")?.as_primitive::<Int64Type>();
        let mode = col(&batch, "mode")?.as_primitive::<UInt8Type>();
        let arr = col(&batch, "arrival_secs")?;
        let dep = col(&batch, "departure_secs")?;
        for i in 0..batch.num_rows() {
            let stops = routes
                .get(&key.value(i))
                .ok_or_else(|| anyhow!("trip of unknown route {}", key.value(i)))?;
            let a = list_value(arr, i)?;
            let d = list_value(dep, i)?;
            if a.len() != stops.len() || d.len() != stops.len() {
                bail!(
                    "a trip of route {} has {} times for {} stops",
                    key.value(i),
                    a.len(),
                    stops.len()
                );
            }
            input.trips.push(TripIn {
                route_key: key.value(i),
                mode: mode.value(i),
                stops: Arc::clone(stops),
                arr: a,
                dep: d,
            });
        }
    }

    for batch in batches(&dir.join("transfers.parquet"))? {
        let from = col(&batch, "from_idx")?.as_primitive::<UInt32Type>();
        let to = col(&batch, "to_idx")?.as_primitive::<UInt32Type>();
        let secs = col(&batch, "secs")?.as_primitive::<Int32Type>();
        for i in 0..batch.num_rows() {
            input
                .transfers
                .push((from.value(i), to.value(i), secs.value(i)));
        }
    }
    Ok((input, meta))
}
