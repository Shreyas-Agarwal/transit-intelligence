//! The MinIO landing prefix — where a converted snapshot's Parquet files go
//! once Publish (`crate::snapshot`) runs, replacing the old local
//! atomic-rename-into-`data/bronze/static/<version>/` behavior.
//!
//! This is explicitly an intermediate handoff to the Python/Iceberg loader
//! (`bronze_load.py`), not a second durable data store: once that loader has
//! committed a version's tables, the landing objects for it are safe to
//! delete (cleanup is deferred/manual for now, not automated here).
//!
//! Every entity file for a version is uploaded first; only once all of them
//! have succeeded is `_SUCCESS` written, carrying this version's ingestion
//! provenance as JSON ([`LandedMeta`]). `bronze_load.py` only ever considers
//! a landing prefix that has `_SUCCESS` — a version that crashed mid-upload
//! simply has none and is invisible to it, so it can never become a
//! half-written Bronze commit.
//!
//! [`LandedMeta::downloaded_at`] is **ingestion time** — when this pipeline
//! fetched the archive. It is not, and must never be conflated with, this
//! GTFS release's real-world *validity* window (`valid_from`/`valid_to`),
//! which only the release's own content (`feed_info.txt`/`calendar.txt`)
//! determines — that computation happens downstream, in `bronze_load.py`, not
//! here. Likewise `version` (`VersionId`, `YYYYMMDD`) is upstream's own
//! publish/extract dating, not a validity timestamp either; see the plan's
//! "Bitemporal model" section for why this distinction is load-bearing.

use std::collections::BTreeMap;
use std::path::Path;

use chrono::{DateTime, Utc};
use futures_util::TryStreamExt;
use object_store::aws::AmazonS3Builder;
use object_store::path::Path as ObjectPath;
use object_store::{ObjectStore, PutPayload};

use crate::config::CkanConfig;
use crate::domain::VersionId;

#[derive(Debug, thiserror::Error)]
pub enum LandingError {
    #[error("failed to configure S3 client: {0}")]
    Configure(#[from] object_store::Error),
    #[error("landing prefix I/O failed: {0}")]
    Io(std::io::Error),
    #[error("failed to (de)serialize landing metadata: {0}")]
    Serde(#[from] serde_json::Error),
}

/// This version's ingestion provenance — written as `_SUCCESS`'s body once
/// every entity file has uploaded. Deliberately just the ingestion-time
/// facts Rust actually knows; domain validity (`valid_from`/`valid_to`) is
/// computed later, from the GTFS content itself, by `bronze_load.py`.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct LandedMeta {
    pub version: VersionId,
    pub source_url: String,
    /// When *this pipeline* fetched the archive — ingestion time, not this
    /// release's real-world validity window. See the module doc comment.
    pub downloaded_at: DateTime<Utc>,
    pub archive_size_bytes: u64,
    pub archive_sha256: String,
    pub publisher_last_modified: Option<String>,
    pub etag: Option<String>,
}

#[derive(Clone)]
pub struct LandingStore {
    store: std::sync::Arc<dyn ObjectStore>,
    prefix: String,
}

impl LandingStore {
    pub fn new(config: &CkanConfig) -> Result<Self, LandingError> {
        let s3 = AmazonS3Builder::new()
            .with_endpoint(&config.s3_endpoint)
            .with_access_key_id(&config.s3_access_key_id)
            .with_secret_access_key(&config.s3_secret_access_key)
            .with_region(&config.s3_region)
            .with_bucket_name(&config.landing_bucket)
            .with_allow_http(true)
            // MinIO expects path-style requests (`endpoint/bucket/key`), not
            // virtual-hosted-style (`bucket.endpoint/key`).
            .with_virtual_hosted_style_request(false)
            .build()?;
        Ok(Self {
            store: std::sync::Arc::new(s3),
            prefix: config.landing_prefix.clone(),
        })
    }

    fn success_path(&self, dir_name: &str) -> ObjectPath {
        ObjectPath::from(format!("{}/{}/_SUCCESS", self.prefix, dir_name))
    }

    /// Lists every `_SUCCESS` marker under the landing prefix and parses its
    /// body, giving the set of versions already landed — this is the
    /// landing-prefix equivalent of the old `manifest::scan_sidecars`, used
    /// by `crate::reconcile` to decide what still needs downloading. A
    /// version with entity files but no `_SUCCESS` (an interrupted upload)
    /// is correctly invisible here, exactly as intended.
    pub async fn scan_landed_versions(&self) -> Result<BTreeMap<VersionId, LandedMeta>, LandingError> {
        let list_prefix = ObjectPath::from(self.prefix.as_str());
        let mut found = BTreeMap::new();

        let entries: Vec<_> = self.store.list(Some(&list_prefix)).try_collect().await?;
        for entry in entries {
            if entry.location.filename() != Some("_SUCCESS") {
                continue;
            }
            let bytes = self.store.get(&entry.location).await?.bytes().await?;
            match serde_json::from_slice::<LandedMeta>(&bytes) {
                Ok(meta) => {
                    found.insert(meta.version.clone(), meta);
                }
                Err(e) => {
                    tracing::warn!(
                        path = %entry.location,
                        error = %e,
                        "_SUCCESS marker is corrupt, ignoring"
                    );
                }
            }
        }
        Ok(found)
    }

    /// Uploads every `*.parquet` file in `parquet_dir` to
    /// `<prefix>/<dir_name>/<file_name>`, then writes `_SUCCESS` last —
    /// see the module doc comment for why the ordering matters.
    pub async fn upload_landing(
        &self,
        parquet_dir: &Path,
        dir_name: &str,
        meta: &LandedMeta,
    ) -> Result<(), LandingError> {
        let mut entries = std::fs::read_dir(parquet_dir).map_err(LandingError::Io)?;
        while let Some(entry) = entries.next().transpose().map_err(LandingError::Io)? {
            let path = entry.path();
            let is_parquet = path
                .extension()
                .is_some_and(|ext| ext.eq_ignore_ascii_case("parquet"));
            if !entry.file_type().map_err(LandingError::Io)?.is_file() || !is_parquet {
                continue;
            }
            let file_name = path
                .file_name()
                .expect("read_dir entries always have a file name")
                .to_string_lossy()
                .to_string();
            let bytes = std::fs::read(&path).map_err(LandingError::Io)?;
            let object_path = ObjectPath::from(format!("{}/{}/{}", self.prefix, dir_name, file_name));
            self.store.put(&object_path, PutPayload::from(bytes)).await?;
        }

        let body = serde_json::to_vec_pretty(meta)?;
        self.store
            .put(&self.success_path(dir_name), PutPayload::from(body))
            .await?;
        Ok(())
    }
}
