import datetime as dt
import logging
import math
import os
import shutil
import tempfile
import warnings
import zipfile
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

import cdsapi  # pyright: ignore

from .._geo_utils import atomic_open
from ..cache import source_cache_dir, source_cache_key
from ..config import ensure_cdsapi_config

if TYPE_CHECKING:
    import pandas as pd

sup_log: bool = False


class BlockInfoFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno != logging.INFO


def era5_request(
    variables: List[str],
    start_date: dt.datetime,
    end_date: dt.datetime,
    monthly_means: bool,
    area: List[float],
    resolution: float = 0.25,
    pressure_levels: Optional[List[str]] = None,
    statistic: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Dataset and CDS request of one chunk; R's .era5_request() builds the same.

    A monthly chunk must be whole years or months of one year: CDS takes every
    year and month pair. With ``statistic``, the request is for ECMWF's daily
    statistics of one year; CDS takes every month and day pair, so the caller
    drops the days outside the range.
    """
    levels = "pressure-levels" if pressure_levels else "single-levels"
    variable = sorted(variables)
    pressure_level = (
        [str(p) for p in sorted(int(float(p)) for p in pressure_levels)]
        if pressure_levels
        else None
    )
    n_days = (end_date.date() - start_date.date()).days + 1
    days = [start_date + dt.timedelta(days=i) for i in range(n_days)]
    if statistic:
        daily: Dict[str, Any] = {
            "product_type": "reanalysis",
            "variable": variable,
            "pressure_level": pressure_level,
            "year": f"{start_date.year}",
            "month": sorted({f"{d.month:02d}" for d in days}),
            "day": sorted({f"{d.day:02d}" for d in days}),
            "daily_statistic": statistic,
            "time_zone": "utc+00:00",
            "frequency": "1_hourly",
            "area": area,
        }
        dataset = f"derived-era5-{levels}-daily-statistics"
        return dataset, {k: v for k, v in daily.items() if v is not None}

    dataset = f"reanalysis-era5-{levels}" + ("-monthly-means" if monthly_means else "")
    request: Dict[str, Any] = {
        "product_type": [
            "monthly_averaged_reanalysis" if monthly_means else "reanalysis"
        ],
        "variable": variable,
    }
    if pressure_level:
        request["pressure_level"] = pressure_level
    if monthly_means:
        first = start_date.year * 12 + start_date.month - 1
        last = end_date.year * 12 + end_date.month - 1
        months = [divmod(m, 12) for m in range(first, last + 1)]
        request["year"] = sorted({str(y) for y, _ in months})
        request["month"] = sorted({f"{m + 1:02d}" for _, m in months})
        request["time"] = ["00:00"]
    else:
        request["date"] = [d.strftime("%Y-%m-%d") for d in days]
        request["time"] = [f"{h:02d}:00" for h in range(24)]
    request["area"] = area
    request["grid"] = [resolution, resolution]
    request["data_format"] = "netcdf"
    request["download_format"] = "unarchived"
    return dataset, request


def era5_request_key(dataset: str, request: Dict[str, Any]) -> str:
    """Cache key of a request, the same in R."""
    return source_cache_key(
        {"source": "era5", "dataset_short_name": dataset, **request}
    )


def _cached_download(key: str) -> Optional[str]:
    for ext in (".nc", ".zip"):
        path = source_cache_dir("era5") / f"{key}{ext}"
        if path.exists():
            return str(path)
    return None


def _retrieve(dataset: str, request: Dict[str, Any], use_cache: bool) -> str:
    """Path of the file CDS sends for request: the cached copy if there is one.

    CDS can send a ZIP for a NetCDF request, so the file keeps what CDS sent and
    is named for it.
    """
    key = era5_request_key(dataset, request)
    cached = _cached_download(key) if use_cache else None
    if cached:
        return cached
    ensure_cdsapi_config()
    fd, tmp = tempfile.mkstemp(prefix="varunayan_era5_")
    os.close(fd)
    client = cdsapi.Client(quiet=sup_log, progress=not sup_log, delete=True)
    client.retrieve(dataset, request, tmp)
    path = tmp + (".zip" if zipfile.is_zipfile(tmp) else ".nc")
    os.replace(tmp, path)
    if not use_cache or os.path.getsize(path) == 0:
        return path
    dest = source_cache_dir("era5") / f"{key}{os.path.splitext(path)[1]}"
    try:
        os.replace(path, dest)
    except OSError:
        # another file system: copy through a temporary file
        try:
            with atomic_open(dest) as out, open(path, "rb") as src:
                shutil.copyfileobj(src, out)
        except OSError as e:
            warnings.warn(f"Could not cache {key}: {e}")
            return path
        os.remove(path)
    return str(dest)


def set_v_downloader(verbosity: int) -> None:
    global sup_log
    logger = logging.getLogger("datapi.legacy_api_client")

    if verbosity == 0:
        logger.addFilter(BlockInfoFilter())
        sup_log = True
    elif verbosity == 1 or verbosity == 2:
        logger.filters = [
            f for f in logger.filters if not isinstance(f, BlockInfoFilter)
        ]
        sup_log = False
    else:
        logger.addFilter(BlockInfoFilter())
        sup_log = True


def _grid_area(
    north: float, west: float, south: float, east: float, resolution: float
) -> List[float]:
    """Snap the area outward to multiples of the resolution.

    CDS aligns the output grid to the corner of the area, so an area such as
    north=37.1 gives cells at 37.1, 36.85, ... Snapping keeps the cells on
    the standard ERA5 grid (the R package does the same).
    """
    k = 1 / resolution
    return [
        min(math.ceil(north * k - 1e-9) / k, 90.0),
        max(math.floor(west * k + 1e-9) / k, -180.0),
        max(math.floor(south * k + 1e-9) / k, -90.0),
        min(math.ceil(east * k - 1e-9) / k, 180.0),
    ]


def download_era5_single_lvl(
    request_id: str,
    variables: List[str],
    start_date: dt.datetime,
    end_date: dt.datetime,
    north: float,
    west: float,
    south: float,
    east: float,
    resolution: float = 0.25,
    frequency: str = "hourly",
    use_cache: bool = True,
    statistic: Optional[str] = None,
) -> str:
    """Download ERA5 single-level data; returns the NetCDF or ZIP file.

    ``frequency`` 'monthly' or 'yearly' uses the monthly-means product, and a
    ``statistic`` (such as 'daily_mean') the daily statistics. A cached
    download of the same request is returned without a new one.
    """
    dataset, request = era5_request(
        variables,
        start_date,
        end_date,
        frequency.lower() in ("monthly", "yearly"),
        _grid_area(north, west, south, east, resolution),
        resolution,
        statistic=statistic,
    )
    return _retrieve(dataset, request, use_cache)


def download_era5_pressure_lvl(
    request_id: str,
    variables: List[str],
    start_date: dt.datetime,
    end_date: dt.datetime,
    north: float,
    west: float,
    south: float,
    east: float,
    pressure_levels: List[str],
    resolution: float = 0.25,
    frequency: str = "hourly",
    use_cache: bool = True,
    statistic: Optional[str] = None,
) -> str:
    """Download ERA5 pressure-level data; returns the NetCDF or ZIP file.

    ``frequency`` 'monthly' or 'yearly' uses the monthly-means product, and a
    ``statistic`` (such as 'daily_mean') the daily statistics. A cached
    download of the same request is returned without a new one.
    """
    dataset, request = era5_request(
        variables,
        start_date,
        end_date,
        frequency.lower() in ("monthly", "yearly"),
        _grid_area(north, west, south, east, resolution),
        resolution,
        pressure_levels,
        statistic,
    )
    return _retrieve(dataset, request, use_cache)


TIMESERIES_DATASET = "reanalysis-era5-single-levels-timeseries"


def download_era5_timeseries(
    variables: List[str],
    start_date: dt.datetime,
    end_date: dt.datetime,
    lat: float,
    lon: float,
) -> "pd.DataFrame":
    """Hourly single-level ERA5 at one point from the CDS time-series endpoint.

    The endpoint returns the series of the nearest grid cell directly. The R
    package uses the same endpoint.

    Args:
        variables: ERA5 variable names, such as ["2m_temperature"].
        start_date: First day.
        end_date: Last day (inclusive).
        lat: Latitude of the point.
        lon: Longitude of the point.

    Returns:
        Wide DataFrame with valid_time, latitude and longitude (of the grid
        cell) and one column per variable (short names, ERA5 units).
    """
    import zipfile

    import pandas as pd

    request = {
        "variable": list(variables),
        "location": {"latitude": lat, "longitude": lon},
        "date": [f"{start_date:%Y-%m-%d}/{end_date:%Y-%m-%d}"],
        "data_format": "csv",
    }
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "timeseries.zip")
        client = cdsapi.Client(quiet=sup_log, delete=True)
        client.retrieve(TIMESERIES_DATASET, request, target)
        if zipfile.is_zipfile(target):
            with zipfile.ZipFile(target) as z:
                name = next(n for n in z.namelist() if n.endswith(".csv"))
                with z.open(name) as f:
                    df = pd.read_csv(f)
        else:
            df = pd.read_csv(target)
    df["valid_time"] = pd.to_datetime(df["valid_time"])
    # ERA5 starts at 1940-01-01 07:00 UTC; CDS returns empty values before it
    return df.dropna(
        subset=[
            c for c in df.columns if c not in ("valid_time", "latitude", "longitude")
        ],
        how="all",
    )
