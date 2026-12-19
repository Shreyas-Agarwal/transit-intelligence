//! H3 hexagons for the map: which cell each station is in, and the cells that cover the country.
//!
//! The Python side does the rest (how much of a cell is land, its canton, the medians), so this
//! writes the cells' outlines and sample points and leaves polygons to the code that has them.

use std::fs::File;
use std::path::Path;
use std::sync::Arc;

use anyhow::{Context, Result, anyhow};
use arrow_array::builder::{Float64Builder, ListBuilder};
use arrow_array::cast::AsArray;
use arrow_array::types::{Float64Type, UInt32Type};
use arrow_array::{ArrayRef, Float64Array, RecordBatch, StringArray, UInt32Array};
use arrow_schema::{DataType, Field, Schema};
use h3o::{CellIndex, LatLng, Resolution};
use parquet::arrow::ArrowWriter;
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;

/// Points of a cell tested for land: the centre, the six corners and six points half way between.
pub const SAMPLES_PER_CELL: usize = 13;

pub struct Job<'a> {
    pub stations: &'a Path,
    pub resolution: u8,
    /// `min_lat, max_lat, min_lon, max_lon`.
    pub bbox: [f64; 4],
    pub out: &'a Path,
}

fn cell_of(lat: f64, lon: f64, resolution: Resolution) -> Result<CellIndex> {
    Ok(LatLng::new(lat, lon)
        .map_err(|e| anyhow!("bad position {lat},{lon}: {e}"))?
        .to_cell(resolution))
}

/// # Errors
/// If the stations cannot be read, the resolution is not an H3 resolution, or a file cannot be
/// written.
pub fn run(job: &Job) -> Result<()> {
    let resolution = Resolution::try_from(job.resolution)
        .map_err(|e| anyhow!("resolution {}: {e}", job.resolution))?;
    std::fs::create_dir_all(job.out)?;

    // Which cell each station is in.
    let file = File::open(job.stations).with_context(|| job.stations.display().to_string())?;
    let mut idx = Vec::new();
    let mut cells = Vec::new();
    for batch in ParquetRecordBatchReaderBuilder::try_new(file)?.build()? {
        let batch = batch?;
        let station = batch
            .column_by_name("station_idx")
            .context("station_idx")?
            .as_primitive::<UInt32Type>()
            .clone();
        let lat = batch
            .column_by_name("lat")
            .context("lat")?
            .as_primitive::<Float64Type>()
            .clone();
        let lon = batch
            .column_by_name("lon")
            .context("lon")?
            .as_primitive::<Float64Type>()
            .clone();
        for i in 0..batch.num_rows() {
            idx.push(station.value(i));
            cells.push(cell_of(lat.value(i), lon.value(i), resolution)?.to_string());
        }
    }
    write(
        &job.out
            .join(format!("station_cells_r{}.parquet", job.resolution)),
        vec![
            Field::new("station_idx", DataType::UInt32, false),
            Field::new("cell", DataType::Utf8, false),
        ],
        vec![
            Arc::new(UInt32Array::from(idx)),
            Arc::new(StringArray::from(cells)),
        ],
    )?;

    // The cells that cover the box: a lattice of points closer together than a cell's edge finds
    // every cell that holds one.
    let edge_km = resolution.edge_length_km();
    let step_lat = edge_km * 0.5 / 111.0;
    let [min_lat, max_lat, min_lon, max_lon] = job.bbox;
    let mut cover = std::collections::BTreeSet::new();
    let mut lat = min_lat;
    while lat <= max_lat {
        let step_lon = step_lat / lat.to_radians().cos();
        let mut lon = min_lon;
        while lon <= max_lon {
            cover.insert(cell_of(lat, lon, resolution)?);
            lon += step_lon;
        }
        lat += step_lat;
    }

    let mut ids = Vec::new();
    let (mut centre_lat, mut centre_lon) = (Vec::new(), Vec::new());
    let mut outline = ListBuilder::new(Float64Builder::new());
    let (mut s_cell, mut s_lat, mut s_lon) = (Vec::new(), Vec::new(), Vec::new());
    for cell in &cover {
        let id = cell.to_string();
        let centre = LatLng::from(*cell);
        ids.push(id.clone());
        centre_lat.push(centre.lat());
        centre_lon.push(centre.lng());
        let corners: Vec<(f64, f64)> = cell.boundary().iter().map(|p| (p.lat(), p.lng())).collect();
        for (la, lo) in &corners {
            outline.values().append_value(*lo);
            outline.values().append_value(*la);
        }
        outline.append(true);
        let mut points = vec![(centre.lat(), centre.lng())];
        points.extend(corners.iter().copied());
        points.extend(
            corners
                .iter()
                .map(|(la, lo)| ((la + centre.lat()) / 2.0, (lo + centre.lng()) / 2.0)),
        );
        debug_assert_eq!(points.len(), 1 + 2 * corners.len());
        for (la, lo) in points {
            s_cell.push(id.clone());
            s_lat.push(la);
            s_lon.push(lo);
        }
    }
    let outline_array: ArrayRef = Arc::new(outline.finish());
    write(
        &job.out.join(format!("cells_r{}.parquet", job.resolution)),
        vec![
            Field::new("cell", DataType::Utf8, false),
            Field::new("lat", DataType::Float64, false),
            Field::new("lon", DataType::Float64, false),
            Field::new("outline", outline_array.data_type().clone(), true),
        ],
        vec![
            Arc::new(StringArray::from(ids)),
            Arc::new(Float64Array::from(centre_lat)),
            Arc::new(Float64Array::from(centre_lon)),
            outline_array,
        ],
    )?;
    write(
        &job.out
            .join(format!("cell_samples_r{}.parquet", job.resolution)),
        vec![
            Field::new("cell", DataType::Utf8, false),
            Field::new("lat", DataType::Float64, false),
            Field::new("lon", DataType::Float64, false),
        ],
        vec![
            Arc::new(StringArray::from(s_cell)),
            Arc::new(Float64Array::from(s_lat)),
            Arc::new(Float64Array::from(s_lon)),
        ],
    )?;
    println!(
        "resolution {}: {} cells cover the box, edge {:.2} km, area {:.2} km²",
        job.resolution,
        cover.len(),
        edge_km,
        resolution.area_km2()
    );
    Ok(())
}

fn write(path: &Path, fields: Vec<Field>, columns: Vec<ArrayRef>) -> Result<()> {
    let schema = Arc::new(Schema::new(fields));
    let batch = RecordBatch::try_new(Arc::clone(&schema), columns)?;
    let tmp = path.with_extension("parquet.tmp");
    let mut writer = ArrowWriter::try_new(File::create(&tmp)?, schema, None)?;
    writer.write(&batch)?;
    writer.close()?;
    std::fs::rename(&tmp, path)?;
    Ok(())
}
