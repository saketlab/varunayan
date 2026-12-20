"""Convert the downloaded ERA5 grid to the long era5ify_* output, as in R."""

from typing import List

import pandas as pd

from .variable_lists import (
    MONTHLY_MEANS_UNSUPPORTED,
    exclude_cols,
    get_aggregation_method,
    is_sum_var,
)

TEMP_VARS = {
    "2m_temperature", "2m_dewpoint_temperature", "skin_temperature",
    "sea_surface_temperature", "soil_temperature_level_1",
    "soil_temperature_level_2", "soil_temperature_level_3",
    "soil_temperature_level_4", "temperature",
    "maximum_2m_temperature_since_previous_post_processing",
    "minimum_2m_temperature_since_previous_post_processing",
    "t2m", "d2m", "skt", "sst", "stl1", "stl2", "stl3", "stl4", "t",
    "mx2t", "mn2t",
}  # fmt: skip

PRECIP_VARS = {
    "total_precipitation", "convective_precipitation",
    "large_scale_precipitation", "snowfall", "total_evaporation", "evaporation",
    "tp", "cp", "lsp", "sf", "e",
}  # fmt: skip

_PERIODS = {"daily": "D", "weekly": "W-SUN", "monthly": "M", "yearly": "Y"}

ACCUMULATIONS = ("total", "daily_mean")


def check_accumulation(accumulation: str) -> str:
    """Validate ``accumulation``: 'total' or 'daily_mean'.

    Accumulated variables (precipitation, evaporation, runoff, radiation
    totals) aggregated to a coarser frequency are returned as the total over
    each period ('total') or as the mean daily amount ('daily_mean', for
    example mm/day). Other variables are not affected.
    """
    if accumulation not in ACCUMULATIONS:
        raise ValueError(
            f"accumulation must be one of {ACCUMULATIONS}, got {accumulation!r}"
        )
    return accumulation


def convert_era5_units(data: pd.DataFrame) -> pd.DataFrame:
    """Convert Kelvin to Celsius and metres to millimetres.

    Args:
        data: Long DataFrame with ``variable`` and ``value``.

    Returns:
        A copy with converted temperature and precipitation values.
    """
    out = data.copy()
    temp = out["variable"].isin(TEMP_VARS)
    precip = out["variable"].isin(PRECIP_VARS)
    out.loc[temp, "value"] = out.loc[temp, "value"] - 273.15
    out.loc[precip, "value"] = out.loc[precip, "value"] * 1000
    return out


def to_long_grid(
    df: pd.DataFrame,
    frequency: str,
    convert_units: bool = True,
    accumulation: str = "total",
    dropna: bool = False,
) -> pd.DataFrame:
    """Aggregate each grid cell in time and return the long output.

    Monthly and yearly rows are monthly means, except those of maximum and
    minimum temperature, which are hourly. The monthly-means product gives the
    mean daily value of an accumulated variable (for example precipitation), so
    such values are multiplied by the number of days in the month: monthly and
    yearly data are totals. A yearly mean weighs each month by its days.

    Args:
        df: Wide grid from the NetCDF files (``valid_time``, ``latitude``,
            ``longitude``, optional ``pressure_level``, one column per variable).
        frequency: ``hourly``, ``daily``, ``weekly``, ``monthly`` or ``yearly``.
        convert_units: Convert to Celsius and millimetres.
        accumulation: ``total`` (sum over each period) or ``daily_mean``
            (that total divided by the number of days with data) for
            accumulated variables.
        dropna: Drop missing values first, as R's NetCDF reader does. Chunks
            of different variables leave gaps in the wide grid.

    Returns:
        Long DataFrame sorted by time, latitude, longitude and variable.
    """
    keys = ["valid_time", "latitude", "longitude"]
    if "pressure_level" in df.columns:
        keys.append("pressure_level")
    var_cols = [c for c in df.columns if c not in exclude_cols and c not in keys]
    var_cols = [
        c for c in var_cols if c != "feature" and pd.api.types.is_numeric_dtype(df[c])
    ]

    long = df[keys + var_cols].melt(
        id_vars=keys, var_name="variable", value_name="value"
    )
    long["valid_time"] = pd.to_datetime(long["valid_time"])
    long["value"] = long["value"].astype("float64")
    if dropna:
        long = long[long["value"].notna()].reset_index(drop=True)

    check_accumulation(accumulation)
    daily_mean = accumulation == "daily_mean"
    sums = long["variable"].isin([c for c in var_cols if is_sum_var(c)])
    # _days: days a row covers, the weight of a mean and the divisor of daily_mean
    if frequency in ("monthly", "yearly"):
        means = ~long["variable"].isin(MONTHLY_MEANS_UNSUPPORTED)
        days = long["valid_time"].dt.days_in_month.astype("float64")
        # a monthly mean of an accumulated variable is a mean daily amount
        long.loc[sums & means, "value"] *= days[sums & means]
        long["_days"] = days.where(means & long["value"].notna())
    elif frequency != "hourly" and daily_mean:
        day = long.loc[sums, "valid_time"].dt.normalize()
        per_day = long[sums].groupby(keys[1:] + ["variable", day])["value"]
        long.loc[sums, "_days"] = 1.0 / per_day.transform("size")

    if frequency != "hourly":
        if frequency not in _PERIODS:
            raise ValueError(f"Unknown frequency '{frequency}'")
        long["valid_time"] = (
            long["valid_time"].dt.to_period(_PERIODS[frequency]).dt.start_time
        )
        group = keys + ["variable"]
        parts: List[pd.DataFrame] = []
        for variable, part in long.groupby("variable", sort=False):
            how = get_aggregation_method(str(variable))
            # months weigh by their days in a year
            weigh = how == "mean" and frequency == "yearly"
            if weigh:
                part = part.assign(value=part["value"] * part["_days"])
            divide = weigh or (how == "sum" and daily_mean)
            cols = ["value", "_days"] if divide else ["value"]
            grouped = part.groupby(group, as_index=False)[cols]
            # min_count=1: an all-missing group stays missing (as in R), not 0.
            agg = (
                grouped.sum(min_count=1) if divide or how == "sum" else grouped.agg(how)
            )
            if divide:
                agg["value"] /= agg.pop("_days")
            parts.append(agg)
        if parts:
            long = pd.concat(parts, ignore_index=True)
    long = long.drop(columns="_days", errors="ignore")

    long = long.rename(columns={"valid_time": "datetime"})
    if frequency in ("monthly", "yearly"):
        long["year"] = long["datetime"].dt.year
    if frequency == "monthly":
        long["month"] = long["datetime"].dt.month
    if convert_units:
        long = convert_era5_units(long)

    sort_cols = ["datetime", "latitude", "longitude"] + keys[3:] + ["variable"]
    return long.sort_values(sort_cols, ignore_index=True)
