//! Filesystem layout under `domains/gtfs_s/raw/` — one place that knows every
//! path convention from the design doc (§2, §5, §11), so nothing else has to
//! hand-build paths. Only staging (disposable) and control-plane (`.work/`,
//! `.updater.lock`) paths remain here — the published data itself lives in
//! MinIO (`crate::landing`), not under `raw_dir`.

use std::path::PathBuf;

#[derive(Clone)]
pub struct RawLayout {
    raw_dir: PathBuf,
}

impl RawLayout {
    pub fn new(raw_dir: PathBuf) -> Self {
        Self { raw_dir }
    }

    pub fn root(&self) -> &std::path::Path {
        &self.raw_dir
    }

    pub fn staging_dir(&self) -> PathBuf {
        self.raw_dir.join(".staging")
    }

    /// Path for the in-progress download before the transfer completes.
    pub fn staging_part_path(&self, snapshot_dir_name: &str) -> PathBuf {
        self.staging_dir()
            .join(format!("{snapshot_dir_name}.zip.part"))
    }

    /// Path the download is renamed to once the transfer completes without error.
    pub fn staging_zip_path(&self, snapshot_dir_name: &str) -> PathBuf {
        self.staging_dir().join(format!("{snapshot_dir_name}.zip"))
    }

    /// Staging extraction directory for the raw CSVs pulled out of the zip —
    /// never the final name, and never retained past Tier 1 validation +
    /// Parquet conversion (design doc §6, §8).
    pub fn staging_extract_dir(&self, snapshot_dir_name: &str) -> PathBuf {
        self.staging_dir().join(snapshot_dir_name)
    }

    /// Staging directory for the Parquet files converted from the CSVs above.
    /// This is what actually gets uploaded to the MinIO landing prefix
    /// (`crate::landing`) — the CSV staging directory is deleted once
    /// conversion succeeds, and this directory itself is deleted once the
    /// upload succeeds; nothing under `raw_dir` is durable storage anymore.
    pub fn staging_parquet_dir(&self, snapshot_dir_name: &str) -> PathBuf {
        self.staging_dir()
            .join(format!("{snapshot_dir_name}.parquet"))
    }

    pub fn lock_path(&self) -> PathBuf {
        self.raw_dir.join(".updater.lock")
    }

    /// Durable control-plane directory: one JSON record per version tracking
    /// *what work should happen* (see `crate::work_state`). What was actually
    /// published is tracked separately, in MinIO (`_SUCCESS` markers under
    /// the landing prefix, see `crate::landing`) rather than under `raw_dir`.
    pub fn work_dir(&self) -> PathBuf {
        self.raw_dir.join(".work")
    }

    pub fn work_state_path(&self, version: &crate::domain::VersionId) -> PathBuf {
        self.work_dir().join(format!("{version}.json"))
    }
}
