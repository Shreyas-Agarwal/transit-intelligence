"""Service calendar: "which services run on date X" (ADR 0015).

GTFS expresses this in two tables that must be combined: `calendar` (a weekly
pattern between a start and end date) and `calendar_dates` (per-date
exceptions: type 1 *adds* a service on a date, type 2 *removes* it). This
module expands them into one flat `service_days` table — `(service_id, date)`,
one row per date a service actually runs — which is what both the weighted map
(trips per weekday) and the scheduled-vehicle animation (trips running on a
chosen date) join against.

Named `service_calendar` so it can't shadow the standard-library `calendar`.
"""

from __future__ import annotations

import polars as pl

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_CALENDAR_COLUMNS = ("service_id", "start_date", "end_date", *WEEKDAYS)


def _expand_calendar(calendar: pl.LazyFrame) -> pl.LazyFrame:
    runs_on = pl.concat_list([pl.col(d).fill_null(False) for d in WEEKDAYS])
    return (
        calendar.filter(pl.col("start_date") <= pl.col("end_date"))
        .select(
            "service_id",
            pl.date_ranges("start_date", "end_date").alias("date"),
            runs_on.alias("_runs_on"),
        )
        .explode("date", empty_as_null=False)
        # weekday(): Monday = 1 .. Sunday = 7
        .filter(pl.col("_runs_on").list.get(pl.col("date").dt.weekday() - 1))
        .select("service_id", "date")
    )


def build_service_days(
    calendar: pl.LazyFrame | None,
    calendar_dates: pl.LazyFrame | None,
    service_ids: pl.DataFrame | None = None,
) -> pl.DataFrame | None:
    """`service_days_plan`, collected."""
    plan = service_days_plan(calendar, calendar_dates, service_ids)
    return None if plan is None else plan.collect(engine="streaming")


def service_days_plan(
    calendar: pl.LazyFrame | None,
    calendar_dates: pl.LazyFrame | None,
    service_ids: pl.DataFrame | None = None,
) -> pl.LazyFrame | None:
    """`(service_id, date)` for every date a service runs. Restrict to
    `service_ids` (a one-column frame) to avoid expanding services the caller
    doesn't use. `None` when the feed has no calendar information at all (or
    the tables lack the contract's typed columns)."""
    parts: list[pl.LazyFrame] = []
    keep = service_ids.lazy().select("service_id") if service_ids is not None else None

    if calendar is not None and set(_CALENDAR_COLUMNS) <= set(calendar.collect_schema().names()):
        if keep is not None:
            calendar = calendar.join(keep, on="service_id", how="semi")
        parts.append(_expand_calendar(calendar))

    exceptions = None
    if calendar_dates is not None:
        names = calendar_dates.collect_schema().names()
        if {"service_id", "date", "exception_type"} <= set(names):
            exceptions = calendar_dates.select("service_id", "date", "exception_type")
            if keep is not None:
                exceptions = exceptions.join(keep, on="service_id", how="semi")

    if not parts and exceptions is None:
        return None

    days = pl.concat(parts) if parts else None
    if exceptions is not None:
        removed = exceptions.filter(pl.col("exception_type") == 2).select("service_id", "date")
        added = exceptions.filter(pl.col("exception_type") == 1).select("service_id", "date")
        if days is not None:
            days = days.join(removed, on=["service_id", "date"], how="anti")
            days = pl.concat([days, added])
        else:
            days = added
    assert days is not None
    return days.unique().sort("service_id", "date")


def weekday_date_counts(
    service_days: pl.DataFrame | pl.LazyFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Inputs to "average trips on a Monday" style weights.

    Returns `(per_service, per_weekday)`:
    * `per_service`: `(service_id, dow, n_dates)` — how many Mondays, Tuesdays,
      ... each service runs on.
    * `per_weekday`: `(dow, n_total)` — how many distinct dates of each weekday
      have any service at all (the denominator).
    `dow` is ISO: Monday = 1 .. Sunday = 7."""
    dated = service_days.lazy().with_columns(pl.col("date").dt.weekday().cast(pl.Int8).alias("dow"))
    per_service = dated.group_by("service_id", "dow").agg(pl.len().cast(pl.UInt32).alias("n_dates"))
    per_weekday = (
        dated.select("date", "dow")
        .unique()
        .group_by("dow")
        .agg(pl.len().cast(pl.UInt32).alias("n_total"))
    )
    per_service_df, per_weekday_df = pl.collect_all([per_service, per_weekday], engine="streaming")
    return per_service_df, per_weekday_df
