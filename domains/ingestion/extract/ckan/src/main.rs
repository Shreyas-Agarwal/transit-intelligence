//! Entrypoint. Intended to be invoked once per scheduled run (design doc §10
//! leaves the scheduling mechanism — cron, GitHub Actions, etc. — outside this
//! binary's scope). Each invocation performs one full recovery + discover +
//! download + publish pass and exits.

use clap::Parser;

use ckan::config::CkanConfig;
use ckan::paths::RawLayout;
use ckan::pipeline::ConcurrencyConfig;

#[derive(Parser)]
#[command(
    name = "ckan",
    about = "Detects and downloads new GTFS-S snapshots from opentransportdata.swiss's CKAN catalog"
)]
struct Cli {}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let _cli = Cli::parse();

    // Held for the rest of `main`: dropping it (at the end of this function,
    // on every return path including an early `?`) is what flushes traces
    // and metrics to the configured exporter — see
    // `ti_common::observability` for why a short-lived CLI needs that rather
    // than relying on a background export timer.
    let _observability = ti_common::observability::init(
        ti_common::observability::ServiceInfo {
            name: "ckan-gtfs-downloader",
            version: env!("CARGO_PKG_VERSION"),
        },
        ti_common::observability::ExporterKind::from_env(),
    );

    let cfg = CkanConfig::from_env()?;
    let layout = RawLayout::new(cfg.raw_dir.clone());

    let api_http = ti_common::http::build_client(cfg.api_connect_timeout, cfg.api_request_timeout)?;
    let download_http =
        ti_common::http::build_client(cfg.download_connect_timeout, cfg.download_request_timeout)?;

    let ckan_client = ckan::ckan_client::CkanClient::new(
        api_http,
        cfg.ckan_api_url.clone(),
        cfg.dataset_id.clone(),
        cfg.credentials.clone(),
    );

    let landing = ckan::landing::LandingStore::new(&cfg)?;

    let summary = ckan::pipeline::run(
        &layout,
        &ckan_client,
        &download_http,
        &landing,
        cfg.cutoff_version.as_ref(),
        ConcurrencyConfig {
            max_concurrent_versions: cfg.max_concurrent_versions,
            max_queued_versions: cfg.max_queued_versions,
            max_concurrent_downloads: cfg.max_concurrent_downloads,
            max_concurrent_processing: cfg.max_concurrent_processing,
        },
    )
    .await
    .inspect_err(|e| tracing::error!(error = %e, "updater run failed"))?;

    // The run itself succeeded (recovery, discovery, and manifest bookkeeping
    // all completed) even if individual versions failed — those are recorded
    // and retried next run, not fatal to the process. A non-zero exit here
    // just makes CI/cron notice a partial failure instead of it only showing
    // up in the summary log.
    anyhow::ensure!(
        summary.failed == 0,
        "{} version(s) failed this run; see log above",
        summary.failed
    );

    Ok(())
}
