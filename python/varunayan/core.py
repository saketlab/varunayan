import datetime as dt
import logging
import math
import os
import re
import tempfile
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from .cache import (
    get_cache_dir,
    load_cached_frame,
    save_cached_frame,
    source_cache_key,
)
from .config import (
    CDSAuthError,
    ensure_cdsapi_config,
    has_cds_credentials,
    set_v_config,
)
from .download import (
    aws_s3_refusal,
    download_era5_aws_s3,
    download_era5_pressure_lvl,
    download_era5_single_lvl,
    download_era5_timeseries,
    resolve_era5_source,
    set_v_downloader,
)
from .processing import (
    extract_download,
    filter_netcdf_by_shapefile,
    set_v_data_agg,
    set_v_data_fil,
    set_v_file_han,
    sum_vars,
)
from .processing.grid_output import (
    check_accumulation,
    to_long_grid,
)
from .processing.variable_lists import (
    MONTHLY_MEANS_UNSUPPORTED,
    exclude_cols,
    get_aggregation_method,
    is_period_var,
)
from .util import (
    Colors,
    convert_to_geojson,
    get_bounding_box,
    get_logger,
    is_valid_geojson,
    load_json_with_encoding,
    set_v_geoj_utl,
)

logger = get_logger(level=logging.DEBUG)
always_logger = get_logger(name="log_always", level=logging.INFO)

SUM_VARS = sum_vars


@dataclass
class ProcessingParams:
    request_id: str
    variables: List[str]
    start_date: dt.datetime
    end_date: dt.datetime
    frequency: str = "hourly"
    resolution: float = 0.25
    dataset_type: str = "single"
    pressure_levels: Optional[List[str]] = None
    north: Optional[float] = None
    south: Optional[float] = None
    east: Optional[float] = None
    west: Optional[float] = None
    geojson_data: Optional[Dict[str, Any]] = None
    convert_units: bool = True
    accumulation: str = "total"
    use_cache: bool = True
    level: str = "union"
    failed_chunks: Optional[List[str]] = None
    # set on each chunk: "monthly" (means), "hourly", "daily" (statistics) or "aws_s3"
    product: str = "hourly"
    statistic: Optional[str] = None
    source: str = "auto"

    @property
    def shift(self) -> bool:
        """Whether period-ending values move back an hour."""
        return _needs_shift(self.product, self.frequency, self.variables)


class CDSRequestFailed(RuntimeError):
    """CDS refused a request, or every attempt to download it failed."""


class CDSQueueFull(CDSRequestFailed):
    """The CDS queue stayed full after every retry."""


class CDSRequestTooLarge(RuntimeError):
    """CDS refused the request as too large; a smaller request can succeed."""


def _is_queue_full(message: str) -> bool:
    """CDS refuses a request while the user has too many queued for the dataset."""
    return "Maximum number queued requests" in message


def _retry_wait(message: str, default: float) -> float:
    """Seconds to wait before CDS is asked again."""
    if not _is_queue_full(message):
        return default
    logger.warning("CDS queued-request limit reached; cancel stale CDS jobs.")
    return 60


def _is_job_failure(message: str) -> bool:
    """CDS accepted the job, then it failed."""
    return bool(re.search(r"(job|request) has failed", message, re.I))


def _is_size_error(message: str) -> bool:
    return bool(re.search(r"cost limits|too large", message, re.I))


def _is_auth_error(message: str) -> bool:
    pattern = r"\b401\b|unauthori[sz]ed|authentication|incomplete configuration file"
    return bool(re.search(pattern, message, re.I))


def set_verbosity(verbosity: int) -> None:
    if verbosity == 0:
        logger.setLevel(logging.WARNING)

    elif verbosity == 1:
        logger.setLevel(logging.INFO)

    elif verbosity == 2:
        logger.setLevel(logging.DEBUG)

    else:
        logger.warning(
            f"Invalid verbosity level: {verbosity}. Defaulting to WARNING level (verbosity level = 0)."
        )
        logger.setLevel(logging.WARNING)

    set_v_data_agg(verbosity)
    set_v_data_fil(verbosity)
    set_v_file_han(verbosity)
    set_v_geoj_utl(verbosity)
    set_v_config(verbosity)
    set_v_downloader(verbosity)
    # Banners, the mini map and the results summary only at verbosity 1 or 2.
    always_logger.setLevel(logging.INFO if verbosity in (1, 2) else logging.WARNING)
    for handler in always_logger.handlers:
        handler.setLevel(always_logger.level)


def download_with_retry(
    download_func: Callable[..., Optional[str]],
    params: ProcessingParams,
) -> Optional[str]:
    """Generic download function with retry logic"""
    max_retries = 5
    retry_delay = 30

    download_args = {
        "request_id": params.request_id,
        "variables": params.variables,
        "start_date": params.start_date,
        "end_date": params.end_date,
        "north": params.north,
        "west": params.west,
        "south": params.south,
        "east": params.east,
        "resolution": params.resolution,
        "frequency": "monthly" if params.product == "monthly" else "hourly",
        "use_cache": params.use_cache,
        "statistic": params.statistic,
    }
    # a shifted chunk needs 00:00 of the next day
    if params.shift:
        download_args["end_date"] = params.end_date + dt.timedelta(days=1)

    if download_func == download_era5_pressure_lvl:
        download_args["pressure_levels"] = params.pressure_levels

    for attempt in range(max_retries + 1):
        try:
            logger.info(
                f"  → Downloading ERA5 data (attempt {attempt + 1}/{max_retries + 1})..."
            )
            download_file = download_func(**download_args)
            logger.info(
                f"  {Colors.GREEN}✓ Download completed: {download_file}{Colors.RESET}"
            )
            return download_file
        except CDSAuthError:
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(
                f"  {Colors.RED}✗ Download attempt {attempt + 1} failed: {error_msg}{Colors.RESET}"
            )

            if _is_auth_error(error_msg):
                raise CDSAuthError(
                    f"CDS refused the credentials: {error_msg}. Check CDS_API_KEY "
                    "or ~/.cdsapirc."
                ) from e
            if _is_size_error(error_msg):
                raise CDSRequestTooLarge(error_msg) from e
            # the caller downloads hourly data in its place
            if params.product == "daily" and _is_queue_full(error_msg):
                raise CDSRequestFailed(error_msg) from e

            if attempt < max_retries:
                time.sleep(_retry_wait(error_msg, retry_delay))
            else:
                logger.error(
                    f"  {Colors.RED}✗ All {max_retries + 1} download attempts failed{Colors.RESET}"
                )
                # as in R: a generic failure of a long request is taken as size
                span = (params.end_date - params.start_date).days
                if _is_job_failure(error_msg) and span > 400:
                    raise CDSRequestTooLarge(error_msg) from e
                if _is_queue_full(error_msg):
                    raise CDSQueueFull(error_msg) from e
                raise CDSRequestFailed(error_msg) from e

    raise RuntimeError("Download failed after maximum retries")


# fields (variable x time step x level) per request
CDS_FIELD_LIMIT_HOURLY = 120_000
CDS_FIELD_LIMIT_MONTHLY = 10_000
# CDS limits the queued requests per dataset
CDS_WORKERS = 1
AWS_S3_WORKERS = 4


def _monthly_means(params: ProcessingParams) -> bool:
    """Monthly or yearly data, and the monthly-means product has every variable."""
    return params.frequency in ("monthly", "yearly") and not (
        MONTHLY_MEANS_UNSUPPORTED & set(params.variables)
    )


DAILY_STATISTICS = {
    "sum": "daily_sum",
    "max": "daily_maximum",
    "min": "daily_minimum",
    "mean": "daily_mean",
}


def _chunk_size(params: ProcessingParams) -> int:
    """Years (monthly means) or days per CDS request, as in R.

    90% of the CDS limit; at most a year of days, so long requests run side by side.
    """
    n = max(len(params.variables), 1) * max(len(params.pressure_levels or []), 1)
    if _monthly_means(params):
        years = int(CDS_FIELD_LIMIT_MONTHLY * 0.9) // (n * 12)
        return max(min(years, 30), 1)
    return min(max(int(CDS_FIELD_LIMIT_HOURLY * 0.9) // (n * 24), 1), 366)


def _needs_shift(product: str, frequency: str, variables: List[str]) -> bool:
    """Hourly data aggregated to days or longer; as R's .needs_shift()."""
    return (
        product == "hourly"
        and frequency != "hourly"
        and any(is_period_var(v) for v in variables)
    )


def _aws_s3_chunks(params: ProcessingParams) -> List[ProcessingParams]:
    """One chunk per month, as R's .aws_s3_chunks().

    Monthly and yearly data take whole months, as the monthly-means product does.
    """
    whole = params.frequency in ("monthly", "yearly")
    chunks = []
    for month in pd.period_range(params.start_date, params.end_date, freq="M"):
        first = dt.datetime(month.year, month.month, 1)
        last = dt.datetime(month.year, month.month, month.days_in_month)
        chunks.append(
            replace(
                params,
                start_date=first if whole else max(first, params.start_date),
                end_date=last if whole else min(last, params.end_date),
                product="aws_s3",
                statistic=None,
            )
        )
    return chunks


def _era5_chunks(params: ProcessingParams) -> List[ProcessingParams]:
    """Chunks of a request, as R's .era5_chunks().

    A monthly chunk is whole years or months of one year: CDS takes every
    year x month pair.
    """
    if params.product == "aws_s3":
        return _aws_s3_chunks(params)
    start, end = params.start_date, params.end_date
    one_day = dt.timedelta(days=1)

    def chunk(
        v: List[str],
        product: str,
        s: dt.datetime,
        e: dt.datetime,
        statistic: Optional[str] = None,
    ) -> ProcessingParams:
        return replace(
            params,
            variables=v,
            start_date=s,
            end_date=e,
            product=product,
            statistic=statistic,
        )

    def days_in(
        v: List[str],
        product: str,
        s: dt.datetime,
        e: dt.datetime,
        statistic: Optional[str] = None,
    ) -> List[ProcessingParams]:
        days = _chunk_size(replace(params, variables=v, frequency="hourly"))
        out = []
        while s <= e:
            chunk_end = min(s + dt.timedelta(days=days - 1), e)
            out.append(chunk(v, product, s, chunk_end, statistic))
            s = chunk_end + one_day
        return out

    if params.frequency in ("daily", "weekly") and params.resolution == 0.25:
        groups: Dict[str, List[str]] = {}
        for v in params.variables:
            stat = DAILY_STATISTICS[get_aggregation_method(v)]
            groups.setdefault(stat, []).append(v)
        # a request covers one year
        return [
            c
            for stat in sorted(groups)
            for y in range(start.year, end.year + 1)
            for c in days_in(
                groups[stat],
                "daily",
                max(start, dt.datetime(y, 1, 1)),
                min(end, dt.datetime(y, 12, 31)),
                stat,
            )
        ]

    monthly = params.frequency in ("monthly", "yearly")
    hourly_vars = [
        v for v in params.variables if not monthly or v in MONTHLY_MEANS_UNSUPPORTED
    ]
    monthly_vars = [v for v in params.variables if v not in hourly_vars]
    chunks: List[ProcessingParams] = []

    if monthly_vars:
        sy, ey = start.year, end.year
        if sy == ey:
            chunks.append(chunk(monthly_vars, "monthly", start, end))
        else:
            first = sy + 1 if start.month > 1 else sy
            last = ey - 1 if end.month < 12 else ey
            years = _chunk_size(replace(params, variables=monthly_vars))
            if first > sy:
                chunks.append(
                    chunk(monthly_vars, "monthly", start, dt.datetime(sy, 12, 31))
                )
            for y in range(first, last + 1, years):
                y_end = dt.datetime(min(y + years - 1, last), 12, 31)
                chunks.append(
                    chunk(monthly_vars, "monthly", dt.datetime(y, 1, 1), y_end)
                )
            if last < ey:
                chunks.append(
                    chunk(monthly_vars, "monthly", dt.datetime(ey, 1, 1), end)
                )

    if hourly_vars:
        chunks.extend(days_in(hourly_vars, "hourly", start, end))
    return chunks


def _to_period_start(
    df: pd.DataFrame, start: dt.datetime, end: dt.datetime, shift: bool = True
) -> pd.DataFrame:
    """Move period-ending values back an hour and keep the days start..end.

    A day then runs 01:00 to 00:00, as in ECMWF's daily statistics. As R's
    .to_period_start(), on the wide grid.
    """
    ids = [
        c
        for c in ("valid_time", "latitude", "longitude", "pressure_level")
        if c in df.columns
    ]
    period = [c for c in df.columns if shift and is_period_var(str(c))]
    if period:
        moved = df[ids + period].assign(
            valid_time=df["valid_time"] - pd.Timedelta(hours=1)
        )
        rest = df.drop(columns=period)
        rest_vars = [c for c in rest.columns if c not in ids and c not in exclude_cols]
        df = pd.concat([rest, moved] if rest_vars else [moved], ignore_index=True)
    day = pd.to_datetime(df["valid_time"]).dt.normalize()
    return pd.DataFrame(df[(day >= pd.Timestamp(start)) & (day <= pd.Timestamp(end))])


def _split_chunk(
    start: dt.datetime, end: dt.datetime, monthly: bool, depth: int
) -> List[Tuple[dt.datetime, dt.datetime]]:
    """Halves of a chunk that CDS refused as too large, as R's .split_chunk().

    Whole years split at a year, one year at a month, hourly data at a day.
    """
    span = (end - start).days
    if depth > 6 or (not monthly and span < 30):
        raise ValueError(
            f"The request is still too large after the split to {span} days "
            f"(depth {depth}). Decrease the area or the resolution."
        )
    mid = start + dt.timedelta(days=span // 2)
    if monthly and end.year > start.year:
        mid = dt.datetime(start.year + (end.year - start.year + 1) // 2, 1, 1)
    elif monthly:
        mid = dt.datetime(mid.year, mid.month, 1)
        if mid <= start:
            mid = dt.datetime(start.year + start.month // 12, start.month % 12 + 1, 1)
    if not start < mid <= end:
        raise ValueError(
            f"Cannot divide the range {start:%Y-%m-%d} to {end:%Y-%m-%d} more. "
            "Decrease the area or the resolution."
        )
    return [(start, mid - dt.timedelta(days=1)), (mid, end)]


def process_time_chunks(
    params: ProcessingParams,
    process_func: Callable[[ProcessingParams], Optional[pd.DataFrame]],
) -> Optional[pd.DataFrame]:
    """Download and process the chunks of a request.

    A chunk CDS refuses as too large is split in two. A failed chunk is left
    out with a warning; an authentication failure stops the run. Once a
    product's queue stays full, its other chunks fail at once, or come from S3
    if the source is auto.
    """
    chunks = _era5_chunks(params)
    total = len(chunks)
    full_queues: Set[str] = set()

    def queue_full(p: ProcessingParams) -> List[pd.DataFrame]:
        full_queues.add(p.product)
        refusal: Optional[str] = "source='cds'"
        if p.source == "auto":
            refusal = aws_s3_refusal(
                p.variables, p.dataset_type, p.resolution, p.end_date
            )
        if refusal:
            raise CDSQueueFull(f"The CDS queue is full; no S3 data: {refusal}")
        always_logger.warning("The CDS queue is full; reading ERA5 from AWS S3")
        return [df for c in _aws_s3_chunks(p) for df in run(c)]

    def run(p: ProcessingParams, depth: int = 0) -> List[pd.DataFrame]:
        if p.product in full_queues:
            return queue_full(p)
        try:
            df = process_func(p)
            return [] if df is None else [df]
        except CDSQueueFull:
            return queue_full(p)
        except CDSRequestTooLarge:
            halves = _split_chunk(
                p.start_date, p.end_date, p.product == "monthly", depth
            )
            logger.info(
                f"The chunk {p.start_date:%Y-%m-%d} to {p.end_date:%Y-%m-%d} is too "
                f"large; it is split at {halves[1][0]:%Y-%m-%d}"
            )
            return [
                df
                for s, e in halves
                for df in run(replace(p, start_date=s, end_date=e), depth + 1)
            ]
        except CDSRequestFailed as e:
            if p.product != "daily":
                raise
            logger.warning(
                f"CDS did not run the daily statistics ({e}); downloading hourly data"
            )
            return run(replace(p, product="hourly", statistic=None), depth)

    if total == 1:
        frames = run(chunks[0])
        return pd.concat(frames, ignore_index=True) if frames else None

    for i, p in enumerate(chunks, 1):
        logger.info(
            f"{Colors.CYAN}CHUNK {i}/{total}{Colors.RESET}: "
            f"{p.start_date:%Y-%m-%d} to {p.end_date:%Y-%m-%d}, "
            f"{', '.join(p.variables)}"
        )

    all_data: List[pd.DataFrame] = []
    failed_chunks: List[str] = []
    workers = AWS_S3_WORKERS if chunks[0].product == "aws_s3" else CDS_WORKERS
    with ThreadPoolExecutor(max_workers=min(workers, total)) as pool:
        futures = [pool.submit(run, p) for p in chunks]
        for i, (p, future) in enumerate(zip(chunks, futures), 1):
            try:
                all_data.extend(future.result())
            except CDSAuthError:
                for f in futures:
                    f.cancel()
                raise
            except Exception as e:
                # a lost month biases the longer means
                if p.product == "aws_s3":
                    for f in futures:
                        f.cancel()
                    raise
                logger.error(
                    f"  {Colors.RED}✗ Error processing chunk {i}: {e}{Colors.RESET}"
                )
                failed_chunks.append(
                    f"{p.start_date:%Y-%m-%d} to {p.end_date:%Y-%m-%d}"
                )

    if not all_data:
        raise ValueError("No data was successfully processed from any chunk")

    if failed_chunks:
        params.failed_chunks = failed_chunks
        warnings.warn(
            f"The result is missing {len(failed_chunks)} of {total} chunks: "
            + "; ".join(failed_chunks),
            stacklevel=2,
        )

    return pd.concat(all_data, ignore_index=True)


# pyright: reportUnknownMemberType=false
def _cds_datasets(params: ProcessingParams) -> List[xr.Dataset]:
    download_func = (
        download_era5_pressure_lvl
        if params.pressure_levels
        else download_era5_single_lvl
    )

    download_file = download_with_retry(download_func, params)
    if download_file is None:
        raise ValueError("No valid datasets were processed")

    datasets: List[xr.Dataset] = []
    with tempfile.TemporaryDirectory() as tmp:
        for nc_file in extract_download(download_file, tmp):
            if not nc_file.lower().endswith(".nc"):
                continue
            try:
                # loaded into memory, so the extracted files can go
                with xr.open_dataset(nc_file) as ds:
                    datasets.append(ds.load())
            except Exception as e:
                logger.error(
                    f"    {Colors.RED}✗ Error processing {nc_file}: {e}{Colors.RESET}"
                )
    if not _in_cache(download_file) and os.path.exists(download_file):
        os.remove(download_file)
    return datasets


def _aws_s3_datasets(params: ProcessingParams, reduce: bool) -> List[xr.Dataset]:
    """Datasets of an S3 chunk; reduce gives daily or monthly means.

    Every S3 variable is a mean, so two steps give the same result.
    """
    datasets = download_era5_aws_s3(
        params.variables,
        params.start_date,
        params.end_date,
        north=float(params.north),  # type: ignore[arg-type]
        west=float(params.west),  # type: ignore[arg-type]
        south=float(params.south),  # type: ignore[arg-type]
        east=float(params.east),  # type: ignore[arg-type]
        use_cache=params.use_cache,
    )
    if not reduce or params.frequency == "hourly":
        return datasets
    daily = params.frequency in ("daily", "weekly")
    return [_mean_every(ds, 24 if daily else ds.sizes["valid_time"]) for ds in datasets]


def _mean_every(ds: xr.Dataset, hours: int) -> xr.Dataset:
    out = ds.isel(valid_time=slice(None, None, hours)).astype("float64")
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "Mean of empty slice")
        for name, var in ds.data_vars.items():
            steps = var.values.reshape(-1, hours, *var.shape[1:])
            out[name].values[:] = np.nanmean(steps, axis=1, dtype="float64")
    return out


def process_era5_data(
    params: ProcessingParams, reduce: bool = False
) -> Optional[pd.DataFrame]:
    """Download one chunk and return its wide grid, trimmed to the region and dates."""
    if params.product == "aws_s3":
        datasets = _aws_s3_datasets(params, reduce)
    else:
        datasets = _cds_datasets(params)

    if not datasets:
        raise ValueError("No valid datasets were processed")

    merged_ds: xr.Dataset = xr.merge(datasets) if len(datasets) > 1 else datasets[0]

    if params.geojson_data:
        df = filter_netcdf_by_shapefile(merged_ds, params.geojson_data, None)
    else:
        df = merged_ds.to_dataframe().reset_index()
        north, south = params.north, params.south
        east, west = params.east, params.west
        if None not in (north, south, east, west):
            # The download area is snapped outward to the grid; keep the bbox.
            eps = 1e-6
            df = df[
                df["latitude"].between(float(south) - eps, float(north) + eps)  # type: ignore[arg-type]
                & df["longitude"].between(float(west) - eps, float(east) + eps)  # type: ignore[arg-type]
            ]

    dup_cols = ["valid_time", "latitude", "longitude"]
    if params.pressure_levels:
        dup_cols.append("pressure_level")
    df = df.drop_duplicates(subset=dup_cols)

    if params.product == "aws_s3":
        return pd.DataFrame(df)
    if params.product != "monthly":
        return _to_period_start(df, params.start_date, params.end_date, params.shift)
    # monthly means are stamped on the first of the month
    first = params.start_date.replace(day=1)
    df = df[
        (df["valid_time"] >= pd.Timestamp(first))
        & (df["valid_time"] < pd.Timestamp(params.end_date + dt.timedelta(days=1)))
    ]
    return pd.DataFrame(df)


def _process_reduced(params: ProcessingParams) -> Optional[pd.DataFrame]:
    """process_era5_data(), reduced early to keep long requests out of memory."""
    df = process_era5_data(params, reduce=True)
    to_months = params.frequency in ("monthly", "yearly")
    if df is None or params.product != "hourly" or not to_months:
        return df
    how = {get_aggregation_method(str(c)) for c in _value_columns(df)}
    # only maxima and minima give the same result in two steps
    return _to_months(df) if how and how <= {"max", "min"} else df


def _value_columns(df: pd.DataFrame) -> List[str]:
    ids = {"valid_time", "latitude", "longitude", "pressure_level", "feature"}
    ids.update(exclude_cols)
    return [c for c in df.columns if c not in ids]


def _to_months(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["valid_time", "latitude", "longitude"]
    if "pressure_level" in df.columns:
        keys.append("pressure_level")
    methods = {c: get_aggregation_method(str(c)) for c in _value_columns(df)}
    how = {c: m if m in ("max", "min") else "mean" for c, m in methods.items()}
    month = df["valid_time"].dt.to_period("M").dt.start_time
    # float32 means lose digits
    df = df.astype(dict.fromkeys(how, "float64"))
    return pd.DataFrame(
        df.assign(valid_time=month).groupby(keys, as_index=False).agg(how)
    )


def _in_cache(path: str) -> bool:
    root = os.path.realpath(get_cache_dir())
    return os.path.realpath(path).startswith(root + os.sep)


def aggregate_and_save(
    params: ProcessingParams, df: pd.DataFrame, save_raw: bool
) -> pd.DataFrame:
    """Aggregate each grid cell in time, convert units and save the results."""
    logger.info(
        f"{Colors.BLUE}AGGREGATING DATA ({params.frequency.upper()}){Colors.RESET}"
    )
    start_time = time.time()
    # yearly means need one row per month; raw S3 data is hourly
    grid = _to_months(df) if save_raw and params.frequency == "yearly" else df
    result = to_long_grid(
        grid, params.frequency, params.convert_units, params.accumulation, dropna=True
    )
    logger.info(f"Aggregation completed in:   {time.time() - start_time:.2f} seconds")

    if params.level == "feature" and params.geojson_data:
        result = aggregate_to_features(result, params.geojson_data)

    unique_latlongs = pd.DataFrame(
        df[["latitude", "longitude"]].drop_duplicates().reset_index(drop=True)
    )
    save_results(params, result, unique_latlongs, df, save_raw)
    return result


def aggregate_to_features(
    data: pd.DataFrame, geojson_data: Dict[str, Any]
) -> pd.DataFrame:
    """Mean of the grid cells in each GeoJSON feature, with its properties.

    A feature smaller than a grid cell gets the nearest cell, as in R.
    """
    from .spatial import aggregate_to_polygons

    features = gpd.GeoDataFrame.from_features(geojson_data["features"], crs="EPSG:4326")
    features["feature_id"] = range(1, len(features) + 1)
    by = [c for c in data.columns if c not in ("latitude", "longitude", "value")]
    agg = aggregate_to_polygons(
        data,
        features,
        "value",
        method="point_in_polygon",
        polygon_id_col="feature_id",
        by=by,
        fill_empty=True,
    )
    props = pd.DataFrame(features.drop(columns="geometry"))
    out = props.merge(pd.DataFrame(agg.drop(columns="geometry")), on="feature_id")
    return out.drop(columns="feature_id").reset_index(drop=True)


def save_results(
    params: ProcessingParams,
    aggregated_df: pd.DataFrame,
    unique_latlongs: pd.DataFrame,
    raw_df: pd.DataFrame,
    save_raw: bool,
) -> None:
    """Save all results to files"""

    output_dir = f"{params.request_id}_output"
    always_logger.info(f"\nSaving files to output directory: {output_dir}")
    os.makedirs(output_dir, exist_ok=True)

    csv_output = os.path.join(
        output_dir, f"{params.request_id}_{params.frequency}_data.csv"
    )
    aggregated_df.to_csv(csv_output, index=False)
    always_logger.info(f"  Saved final data to: {csv_output}")

    csv_output = os.path.join(output_dir, f"{params.request_id}_unique_latlongs.csv")
    unique_latlongs.to_csv(csv_output, index=False)
    always_logger.info(f"  Saved unique coordinates to: {csv_output}")

    if save_raw:
        raw_df = raw_df.drop(columns=["number", "expver"], errors="ignore")
        csv_output = os.path.join(output_dir, f"{params.request_id}_raw_data.csv")
        raw_df.to_csv(csv_output, index=False)
        always_logger.info(f"  Saved raw data to: {csv_output}")


def process_era5(params: ProcessingParams, save_raw: bool) -> pd.DataFrame:
    """Main entry point for ERA5 processing"""
    total_start_time = time.time()

    print_processing_header(params)

    validate_inputs(params)

    if params.geojson_data and None in (
        params.north,
        params.south,
        params.east,
        params.west,
    ):
        params.west, params.south, params.east, params.north = get_bounding_box(
            params.geojson_data
        )

    print_bounding_box(params)

    if params.geojson_data and always_logger.isEnabledFor(logging.INFO):
        print("\n\n--- GeoJSON Mini Map ---")
        draw_geojson_ascii(params.geojson_data)

    print_processing_strategy(params)

    source, reason = resolve_era5_source(
        params.source,
        params.variables,
        params.dataset_type,
        params.resolution,
        params.frequency,
        params.start_date,
        params.end_date,
        has_cds_creds=has_cds_credentials(),
    )
    if params.source == "auto":
        always_logger.info(f"ERA5 source: {source} ({reason})")
    if source == "aws_s3":
        params.product = "aws_s3"

    df = process_time_chunks(
        params, process_era5_data if save_raw else _process_reduced
    )

    if df is None:
        raise ValueError("No valid data processed during chunking.")
    final_result = aggregate_and_save(params, df, save_raw)
    print_processing_footer(params, final_result, total_start_time)
    return final_result


def _era5_point_series(
    variables: List[str],
    start: dt.datetime,
    end: dt.datetime,
    lat: float,
    lon: float,
    use_cache: bool,
) -> pd.DataFrame:
    """Unconverted hourly point series; one entry, shared with R, serves both units."""
    key = source_cache_key(
        {
            "source": "era5",
            "kind": "timeseries",
            "variables": sorted(variables),
            "start": start.strftime("%Y-%m-%d"),
            "end": end.strftime("%Y-%m-%d"),
            "latitude": lat,
            "longitude": lon,
        }
    )
    cached = load_cached_frame(key) if use_cache else None
    if cached is not None:
        always_logger.info("Using cached ERA5 time series")
        return cached
    ensure_cdsapi_config()
    wide = download_era5_timeseries(variables, start, end, lat, lon)
    series = to_long_grid(wide, "hourly", False)
    if use_cache:
        save_cached_frame(key, series)
    return series


def print_processing_header(params: ProcessingParams) -> None:
    """Print processing header information"""
    dataset_type = "PRESSURE LEVEL" if params.pressure_levels else "SINGLE LEVEL"
    always_logger.info(f"\n{'=' * 60}")
    always_logger.info(
        f"{Colors.BLUE}STARTING ERA5 {dataset_type} PROCESSING{Colors.RESET}"
    )
    always_logger.info(f"{'=' * 60}")
    always_logger.info(f"Request ID: {params.request_id}")
    always_logger.info(f"Variables: {params.variables}")
    if params.pressure_levels:
        always_logger.info(f"Pressure Levels: {params.pressure_levels}")
    always_logger.info(
        f"Date Range: {params.start_date.strftime('%Y-%m-%d')} to {params.end_date.strftime('%Y-%m-%d')}"
    )
    always_logger.info(f"Frequency: {params.frequency}")
    always_logger.info(f"Resolution: {params.resolution}°")


def validate_inputs(params: ProcessingParams) -> None:
    """Validate all input parameters"""
    if not params.variables:
        raise ValueError("Variables list cannot be empty")
    if params.start_date > params.end_date:
        raise ValueError("Start date cannot be after end date")
    if params.dataset_type == "pressure" and not params.pressure_levels:
        raise ValueError("pressure_levels must be provided for pressure level data")
    logger.info(f"{Colors.GREEN}✓ All inputs validated successfully{Colors.RESET}")


def print_bounding_box(params: ProcessingParams) -> None:
    """Print bounding box information"""
    logger.info("\n--- Bounding Box ---")
    logger.info(f"{Colors.GREEN}✓ Bounding Box calculated:{Colors.RESET}")
    logger.info(f"  North: {params.north:.4f}°")
    logger.info(f"  South: {params.south:.4f}°")
    logger.info(f"  East:  {params.east:.4f}°")
    logger.info(f"  West:  {params.west:.4f}°")
    n, s, e, w = params.north, params.south, params.east, params.west
    if n is not None and s is not None and e is not None and w is not None:
        logger.info(f"  Area:  {abs(e - w):.4f}° × {abs(n - s):.4f}°")


def print_processing_strategy(params: ProcessingParams) -> None:
    """Print processing strategy information"""
    logger.debug("\n--- Processing Strategy ---")
    logger.debug(f"Using monthly dataset: {_monthly_means(params)}")
    logger.debug(f"CDS requests: {len(_era5_chunks(params))}")


def calculate_map_dimensions(
    west: float, east: float, south: float, north: float
) -> Tuple[int, int]:
    """Calculate proportional width/height for ASCII map"""
    geo_width = abs(east - west)
    geo_height = abs(north - south)

    MIN_DIMENSION = 8

    if geo_width == 0 or geo_height == 0:
        return 15, 15  # Fallback for invalid bbox

    avg = (geo_height + geo_width) / 2
    width = int(geo_width * 15 / avg * 2)
    height = int(geo_height * 15 / avg)
    return max(width, MIN_DIMENSION), max(height, MIN_DIMENSION)


def draw_geojson_ascii(geojson_data: Dict[str, Any]) -> None:
    """
    Draws a mini ASCII map showing the GeoJSON polygons.
    :param geojson_data: Loaded GeoJSON data (must be FeatureCollection)
    """
    try:
        geometries = [
            shape(feature["geometry"]) for feature in geojson_data.get("features", [])
        ]
        if len(geometries) > 100:
            print("Too many features in GeoJSON (more than 100). Skipping mini map.")
            return
        if not geometries:
            print("No geometries found in GeoJSON.")
            return

        combined_geom = unary_union(geometries)
        combined_geom = combined_geom.simplify(0.05, preserve_topology=True)

        west, south, east, north = get_bounding_box(geojson_data)

        width, height = calculate_map_dimensions(west, east, south, north)

        x = np.linspace(west, east, width)
        y = np.linspace(south, north, height)

        print(
            f"\n{Colors.BLUE}MINI MAP (Longitude: {west:.2f}° to {east:.2f}°, Latitude: {south:.2f}° to {north:.2f}°):{Colors.RESET}"
        )
        print("┌" + "─" * width + "┐")

        for j in range(height - 1, -1, -1):
            row = ["│"]
            for i in range(width):
                point = Point(x[i], y[j])
                if combined_geom.covers(point):
                    row.append(f"{Colors.GREEN}■{Colors.RESET}")
                else:
                    row.append(f"{Colors.RED}·{Colors.RESET}")
            row.append("│")
            print("".join(row))

        print("└" + "─" * width + "┘")
        print(f" {Colors.GREEN}■{Colors.RESET} = Inside the shape")
        print(f" {Colors.RED}·{Colors.RESET} = Outside the shape")

    except Exception as e:
        print(f"{Colors.YELLOW}Couldn't draw mini map: {str(e)}{Colors.RESET}")


def print_processing_footer(
    params: ProcessingParams, result_df: pd.DataFrame, total_start_time: float
) -> None:
    """Print processing footer information"""
    always_logger.info(f"\n{'=' * 60}")
    always_logger.info(f"{Colors.GREEN}PROCESSING COMPLETE{Colors.RESET}")
    always_logger.info(f"{'=' * 60}")

    always_logger.info(f"\n{Colors.CYAN}RESULTS SUMMARY:{Colors.RESET}")
    always_logger.info(f"{'-' * 40}")
    always_logger.info(f"Variables processed: {len(params.variables)}")
    always_logger.info(
        f"Time period:         {params.start_date.date()} to {params.end_date.date()}"
    )
    always_logger.info(f"Final output shape:  {result_df.shape}")

    elapsed_time = time.time() - total_start_time
    always_logger.info(f"Total complete processing time: {elapsed_time:.2f} seconds")

    always_logger.info("\nFirst 5 rows of aggregated data:")
    always_logger.info(result_df.head())

    dataset_type = "PRESSURE LEVEL" if params.pressure_levels else "SINGLE LEVEL"
    always_logger.info(f"\n{'=' * 60}")
    if params.failed_chunks:
        always_logger.warning(
            f"{Colors.RED}ERA5 {dataset_type} PROCESSING INCOMPLETE. MISSING: "
            f"{'; '.join(params.failed_chunks)}{Colors.RESET}"
        )
    else:
        always_logger.info(
            f"{Colors.BLUE}ERA5 {dataset_type} PROCESSING COMPLETED SUCCESSFULLY{Colors.RESET}"
        )
    always_logger.info(f"{'=' * 60}")


_OUTPUT_DOC = """
    Returns:
        DataFrame in long format, the same as the R package: ``datetime``,
        ``latitude``, ``longitude`` (and ``pressure_level`` for pressure-level
        data), ``variable`` and ``value``. Monthly data also has ``year`` and
        ``month``; yearly data has ``year``. Accumulated variables such as
        precipitation are totals for the period. A day runs from 01:00 to
        00:00 UTC of the next day for totals, maxima and minima, and from
        00:00 to 23:00 for other variables, as in ECMWF's daily statistics.
        When ``convert_units`` is True, temperatures are in Celsius and
        precipitation is in mm.
"""


# Public functions
def era5ify_geojson(
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    json_file: str,
    dataset_type: str = "single",
    pressure_levels: Optional[List[str]] = None,
    frequency: str = "hourly",
    resolution: float = 0.25,
    verbosity: int = 0,
    save_raw: bool = False,
    convert_units: bool = True,
    accumulation: str = "total",
    use_cache: bool = True,
    level: str = "union",
    dist_features: Optional[List[str]] = None,
    source: str = "auto",
) -> pd.DataFrame:
    """Download ERA5 data for the grid cells inside a GeoJSON region.

    Args:
        request_id: Unique identifier for the request.
        variables: Variables to download.
        start_date: Start date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        end_date: End date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        json_file: Path or URL of the GeoJSON file.
        dataset_type: 'single' (single level) or 'pressure' (pressure level).
        pressure_levels: Pressure levels, for example ["1000", "850"].
        frequency: 'hourly', 'daily', 'weekly', 'monthly' or 'yearly'.
        resolution: Grid resolution in degrees (minimum 0.1).
        verbosity: 0 (quiet), 1 (info) or 2 (debug).
        save_raw: Also save the downloaded grid as a CSV file.
        convert_units: Return Celsius and mm in place of Kelvin and metres.
        accumulation: For accumulated variables (precipitation, evaporation,
            radiation) at daily or coarser frequency: 'total' (sum over each
            period) or 'daily_mean' (mean daily amount, for example mm/day).
        use_cache: Reuse the downloaded grid for an identical request.
        source: 'cds' (Copernicus Climate Data Store), 'aws_s3' (the public
            nsf-ncar-era5 bucket: no credentials, single-level analysis
            variables at 0.25 degrees, needs the s3 extra) or 'auto', which
            picks one and also uses S3 if the CDS queue is full.
        level: 'union' gives one row for each grid cell inside the union of
            the features. 'feature' gives one row for each feature (for
            example each district), with the mean of the cells inside it and
            the feature properties in place of latitude and longitude.
        dist_features: Removed. Use ``level="feature"``.
    """
    if dist_features:
        raise ValueError(
            "dist_features was removed: use level='feature', which returns one "
            "row for each feature with all its properties"
        )
    if level not in ("union", "feature"):
        raise ValueError("level must be 'union' or 'feature'")

    check_accumulation(accumulation)
    start_dt = parse_date(start_date)
    end_dt = parse_date(end_date)
    set_verbosity(verbosity)
    dataset_type = _check_dataset_type(dataset_type)

    json_data = load_json_with_encoding(json_file)
    geojson_data = (
        json_data if is_valid_geojson(json_data) else convert_to_geojson(json_data)
    )
    params = ProcessingParams(
        request_id=request_id,
        variables=variables,
        start_date=start_dt,
        end_date=end_dt,
        frequency=frequency,
        resolution=resolution,
        dataset_type=dataset_type,
        pressure_levels=pressure_levels if dataset_type == "pressure" else None,
        geojson_data=geojson_data,
        convert_units=convert_units,
        accumulation=accumulation,
        use_cache=use_cache,
        level=level,
        source=source,
    )
    return process_era5(params, save_raw)


def era5ify_bbox(
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    north: float,
    south: float,
    east: float,
    west: float,
    dataset_type: str = "single",
    pressure_levels: Optional[List[str]] = None,
    frequency: str = "hourly",
    resolution: float = 0.25,
    verbosity: int = 0,
    save_raw: bool = False,
    convert_units: bool = True,
    accumulation: str = "total",
    use_cache: bool = True,
    source: str = "auto",
) -> pd.DataFrame:
    """Download ERA5 data for the grid cells in a bounding box.

    Args:
        request_id: Unique identifier for the request.
        variables: Variables to download.
        start_date: Start date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        end_date: End date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        north: Northern bound.
        south: Southern bound.
        east: Eastern bound.
        west: Western bound.
        dataset_type: 'single' (single level) or 'pressure' (pressure level).
        pressure_levels: Pressure levels, for example ["1000", "850"].
        frequency: 'hourly', 'daily', 'weekly', 'monthly' or 'yearly'.
        resolution: Grid resolution in degrees (minimum 0.1).
        verbosity: 0 (quiet), 1 (info) or 2 (debug).
        save_raw: Also save the downloaded grid as a CSV file.
        convert_units: Return Celsius and mm in place of Kelvin and metres.
        accumulation: For accumulated variables (precipitation, evaporation,
            radiation) at daily or coarser frequency: 'total' (sum over each
            period) or 'daily_mean' (mean daily amount, for example mm/day).
        use_cache: Reuse the downloaded grid for an identical request.
        source: 'cds' (Copernicus Climate Data Store), 'aws_s3' (the public
            nsf-ncar-era5 bucket: no credentials, single-level analysis
            variables at 0.25 degrees, needs the s3 extra) or 'auto', which
            picks one and also uses S3 if the CDS queue is full.
    """
    check_accumulation(accumulation)
    start_dt = parse_date(start_date)
    end_dt = parse_date(end_date)
    set_verbosity(verbosity)
    dataset_type = _check_dataset_type(dataset_type)

    if north <= south or east <= west:
        raise ValueError("Invalid bounding box coordinates")

    params = ProcessingParams(
        request_id=request_id,
        variables=variables,
        start_date=start_dt,
        end_date=end_dt,
        frequency=frequency,
        resolution=resolution,
        dataset_type=dataset_type,
        pressure_levels=pressure_levels if dataset_type == "pressure" else None,
        north=north,
        south=south,
        east=east,
        west=west,
        convert_units=convert_units,
        accumulation=accumulation,
        use_cache=use_cache,
        source=source,
    )
    return process_era5(params, save_raw)


def era5ify_point(
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    lat: float,
    lon: float,
    dataset_type: str = "single",
    pressure_levels: Optional[List[str]] = None,
    frequency: str = "hourly",
    verbosity: int = 0,
    save_raw: bool = False,
    convert_units: bool = True,
    accumulation: str = "total",
    use_cache: bool = True,
    use_timeseries_api: Optional[bool] = None,
    source: str = "auto",
) -> pd.DataFrame:
    """Download ERA5 data for the grid cell nearest to a point.

    The function downloads the 2 x 2 cells of the 0.25 degree grid around the
    point and keeps the cell nearest to it, as the R package does.

    Args:
        request_id: Unique identifier for the request.
        variables: Variables to download.
        start_date: Start date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        end_date: End date, 'YYYY-M-D' or 'YYYY-MM-DD'.
        lat: Latitude of the point.
        lon: Longitude of the point.
        dataset_type: 'single' (single level) or 'pressure' (pressure level).
        pressure_levels: Pressure levels, for example ["1000", "850"].
        frequency: 'hourly', 'daily', 'weekly', 'monthly' or 'yearly'.
        verbosity: 0 (quiet), 1 (info) or 2 (debug).
        save_raw: Also save the downloaded grid as a CSV file.
        convert_units: Return Celsius and mm in place of Kelvin and metres.
        accumulation: For accumulated variables (precipitation, evaporation,
            radiation) at daily or coarser frequency: 'total' (sum over each
            period) or 'daily_mean' (mean daily amount, for example mm/day).
        use_cache: Reuse the downloaded grid for an identical request.
        source: 'cds' (Copernicus Climate Data Store), 'aws_s3' (the public
            nsf-ncar-era5 bucket: no credentials, single-level analysis
            variables at 0.25 degrees, needs the s3 extra) or 'auto', which
            picks one and also uses S3 if the CDS queue is full.
        use_timeseries_api: Use the CDS time-series endpoint, which returns
            the hourly point series directly and is much faster than a gridded
            download; daily and weekly data aggregate it. The default (None)
            uses it for hourly, daily and weekly single-level requests and
            falls back to the gridded download if it fails. As in the R package.
    """
    check_accumulation(accumulation)
    if not -90 <= lat <= 90:
        raise ValueError(f"Invalid latitude: {lat}. Must be between -90 and 90")
    if not -180 <= lon <= 180:
        raise ValueError(f"Invalid longitude: {lon}. Must be between -180 and 180")

    start, end = parse_date(start_date), parse_date(end_date)
    supported = (
        source != "aws_s3"
        and dataset_type.lower() == "single"
        and frequency in ("hourly", "daily", "weekly")
    )
    if use_timeseries_api and not supported:
        raise ValueError(
            "use_timeseries_api needs source='cds' or 'auto', dataset_type='single' "
            "and an hourly, daily or weekly frequency"
        )
    if use_timeseries_api is None:
        chosen, _ = resolve_era5_source(
            source,
            variables,
            dataset_type,
            0.25,
            frequency,
            start,
            end,
            has_cds_creds=has_cds_credentials(),
            is_point=True,
        )
        use_timeseries_api = supported and chosen == "cds"
    if use_timeseries_api:
        set_verbosity(verbosity)
        shift = _needs_shift("hourly", frequency, variables)
        try:
            series = _era5_point_series(
                variables,
                start,
                end + dt.timedelta(days=int(shift)),
                lat,
                lon,
                use_cache,
            )
        except CDSAuthError:
            raise
        except Exception as e:  # any endpoint failure: use the gridded path
            if _is_auth_error(str(e)):
                raise CDSAuthError(f"CDS refused the credentials: {e}") from e
            always_logger.warning(
                f"The CDS time-series endpoint failed ({e}); using the gridded download"
            )
        else:
            keys = ["valid_time", "latitude", "longitude"]
            wide = (
                series.rename(columns={"datetime": "valid_time"})
                .pivot(index=keys, columns="variable", values="value")
                .reset_index()
            )
            wide.columns.name = None
            wide = _to_period_start(wide, start, end, shift)
            return to_long_grid(
                wide, frequency, convert_units, accumulation, dropna=True
            )

    # the 2 x 2 cells of the 0.25 degree grid around the point, as in R
    south = min(math.floor(lat * 4) / 4, 89.75)
    west = min(math.floor(lon * 4) / 4, 179.75)
    data = era5ify_bbox(
        request_id=request_id,
        variables=variables,
        start_date=start_date,
        end_date=end_date,
        north=south + 0.25,
        south=south,
        east=west + 0.25,
        west=west,
        dataset_type=dataset_type,
        pressure_levels=pressure_levels,
        frequency=frequency,
        resolution=0.25,
        verbosity=verbosity,
        save_raw=save_raw,
        convert_units=convert_units,
        accumulation=accumulation,
        use_cache=use_cache,
        source=source,
    )
    # a tie goes to the lowest latitude, then longitude, as in R
    cells = data[["latitude", "longitude"]].drop_duplicates()
    cells = cells.sort_values(["latitude", "longitude"], ignore_index=True)
    best = ((cells["latitude"] - lat) ** 2 + (cells["longitude"] - lon) ** 2).idxmin()
    nearest = (data["latitude"] == cells.at[best, "latitude"]) & (
        data["longitude"] == cells.at[best, "longitude"]
    )
    return pd.DataFrame(data[nearest].reset_index(drop=True))


for _fn in (era5ify_geojson, era5ify_bbox, era5ify_point):
    _fn.__doc__ = (_fn.__doc__ or "") + _OUTPUT_DOC


def _check_dataset_type(dataset_type: str) -> str:
    dataset_type = dataset_type.lower()
    if dataset_type not in ("single", "pressure"):
        raise ValueError(
            f"Invalid dataset_type: {dataset_type}. Must be 'single' or 'pressure'"
        )
    return dataset_type


def parse_date(date_str: str) -> dt.datetime:
    """Parse date string into datetime object"""
    try:
        parts = date_str.split("-")
        return dt.datetime(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        raise ValueError(
            f"Invalid date format: {date_str}. Expected 'YYYY-M-D' or 'YYYY-MM-DD'"
        )
