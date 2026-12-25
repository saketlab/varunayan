"""ERA5 single-level hourly data from the public s3://nsf-ncar-era5 bucket."""

import concurrent.futures
import datetime as dt
import importlib
import importlib.util
import itertools
import os
import time
import warnings
import zlib
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

import numpy as np
import pandas as pd
import requests
import xarray as xr

from ..cache import source_cache_dir, source_cache_key
from .era5_downloader import _cached_download, _grid_area

NSF_NCAR_ERA5_BASE = "https://nsf-ncar-era5.s3.amazonaws.com"

T = TypeVar("T")

# parallel reads per file
_READERS = 8
# newer months can be missing from the bucket
_RECENT_DAYS = 120

# CDS name -> (GRIB code, filename token, NetCDF variable, CDS output column)
AWS_S3_SINGLE_VARS: Dict[str, Tuple[str, str, str, str]] = {
    "2m_temperature": ("167", "2t", "VAR_2T", "t2m"),
    "2m_dewpoint_temperature": ("168", "2d", "VAR_2D", "d2m"),
    "surface_pressure": ("134", "sp", "SP", "sp"),
    "mean_sea_level_pressure": ("151", "msl", "MSL", "msl"),
    "10m_u_component_of_wind": ("165", "10u", "VAR_10U", "u10"),
    "10m_v_component_of_wind": ("166", "10v", "VAR_10V", "v10"),
    "skin_temperature": ("235", "skt", "SKT", "skt"),
    "total_cloud_cover": ("164", "tcc", "TCC", "tcc"),
    "low_cloud_cover": ("186", "lcc", "LCC", "lcc"),
    "medium_cloud_cover": ("187", "mcc", "MCC", "mcc"),
    "high_cloud_cover": ("188", "hcc", "HCC", "hcc"),
    "snow_depth": ("141", "sd", "SD", "sd"),
    "snow_density": ("033", "rsn", "RSN", "rsn"),
    "soil_temperature_level_1": ("139", "stl1", "STL1", "stl1"),
    "soil_temperature_level_2": ("170", "stl2", "STL2", "stl2"),
    "soil_temperature_level_3": ("183", "stl3", "STL3", "stl3"),
    "soil_temperature_level_4": ("236", "stl4", "STL4", "stl4"),
    "volumetric_soil_water_layer_1": ("039", "swvl1", "SWVL1", "swvl1"),
    "volumetric_soil_water_layer_2": ("040", "swvl2", "SWVL2", "swvl2"),
    "volumetric_soil_water_layer_3": ("041", "swvl3", "SWVL3", "swvl3"),
    "volumetric_soil_water_layer_4": ("042", "swvl4", "SWVL4", "swvl4"),
}


def aws_s3_era5_url(variable: str, year: int, month: int) -> str:
    code, short, _, _ = AWS_S3_SINGLE_VARS[variable]
    last_day = pd.Period(year=year, month=month, freq="M").days_in_month
    ym = f"{year:04d}{month:02d}"
    return (
        f"{NSF_NCAR_ERA5_BASE}/e5.oper.an.sfc/{ym}/"
        f"e5.oper.an.sfc.128_{code}_{short}.ll025sc.{ym}0100_{ym}{last_day}23.nc"
    )


def _unsupported(
    variables: List[str], dataset_type: str, resolution: float
) -> Optional[str]:
    if dataset_type.lower() != "single":
        return "source='aws_s3' only supports dataset_type='single'"
    if resolution != 0.25:
        return f"source='aws_s3' only supports resolution=0.25 (got {resolution})"
    missing = [v for v in variables if v not in AWS_S3_SINGLE_VARS]
    if missing:
        return f"source='aws_s3' does not have: {', '.join(missing)}"
    if not all(importlib.util.find_spec(m) for m in ("aiohttp", "fsspec", "h5py")):
        return "source='aws_s3' needs more packages: pip install 'varunayan[s3]'"
    return None


def _s3_url_exists(url: str) -> bool:
    try:
        return requests.head(url, timeout=5).status_code == 200
    except requests.RequestException:
        return False


def aws_s3_refusal(
    variables: List[str], dataset_type: str, resolution: float, end_date: dt.datetime
) -> Optional[str]:
    """Why S3 cannot serve a request, or None if it can."""
    reason = _unsupported(variables, dataset_type, resolution)
    if reason:
        return reason
    if (dt.date.today() - end_date.date()).days <= _RECENT_DAYS:
        url = aws_s3_era5_url(variables[0], end_date.year, end_date.month)
        if not _s3_url_exists(url):
            return f"{end_date:%Y-%m} is not on S3 yet"
    return None


def resolve_era5_source(
    source: str,
    variables: List[str],
    dataset_type: str,
    resolution: float,
    frequency: str,
    start_date: dt.datetime,
    end_date: dt.datetime,
    has_cds_creds: bool,
    is_point: bool = False,
) -> Tuple[str, str]:
    """The source to use, cds or aws_s3, and the reason. As R's .resolve_era5_source()."""
    if source not in ("auto", "cds", "aws_s3"):
        raise ValueError(
            f"Invalid source '{source}'. Must be 'auto', 'cds' or 'aws_s3'."
        )
    if source == "aws_s3":
        reason = _unsupported(variables, dataset_type, resolution)
        if reason:
            raise ValueError(f"{reason}. Use source='cds'.")
    if source != "auto":
        return source, "requested"

    if frequency in ("monthly", "yearly"):
        months = len(pd.period_range(start_date, end_date, freq="M"))
        cds_is_faster = months > 3
    else:
        cds_is_faster = is_point and (end_date - start_date).days >= 31
    if has_cds_creds and cds_is_faster:
        return "cds", "CDS is faster for this request"
    refusal = aws_s3_refusal(variables, dataset_type, resolution, end_date)
    if refusal:
        return "cds", refusal
    if not has_cds_creds:
        return "aws_s3", "no CDS credentials found"
    return "aws_s3", "S3 is faster for this request"


def _retry(read: Callable[[], T], attempts: int = 4) -> T:
    for attempt in range(1, attempts):
        try:
            return read()
        except FileNotFoundError:
            raise
        except Exception:
            time.sleep(2.0 * attempt)
    return read()


def _decode_hdf5_chunk(
    raw: bytes, shape: Tuple[int, ...], dtype: Any, shuffled: bool
) -> "np.ndarray[Any, Any]":
    buf: "np.ndarray[Any, Any]" = np.frombuffer(zlib.decompress(raw), dtype=np.uint8)
    if shuffled:
        buf = buf.reshape(np.dtype(dtype).itemsize, -1).T.ravel()
    out: "np.ndarray[Any, Any]" = np.frombuffer(buf.tobytes(), dtype=dtype)
    return out.reshape(shape)


def _open_remote(url: str) -> Any:
    fsspec = importlib.import_module("fsspec")
    return fsspec.filesystem("https", block_size=262144).open(url, "rb")


def _read_range(session: requests.Session, url: str, offset: int, size: int) -> bytes:
    headers = {"Range": f"bytes={offset}-{offset + size - 1}"}
    resp = session.get(url, headers=headers, timeout=90)
    resp.raise_for_status()
    if len(resp.content) != size:
        raise OSError(f"Short read from {url}: {len(resp.content)} of {size} bytes")
    return resp.content


def _read_month_var(
    url: str,
    nc_var: str,
    name: str,
    start: dt.datetime,
    end: dt.datetime,
    area: List[float],
) -> xr.Dataset:
    """Hourly values of whole days start..end, which lie in one month.

    h5py reads one HDF5 chunk at a time, so the chunks are downloaded directly.
    """
    h5py = importlib.import_module("h5py")
    north, west, south, east = area
    hours = range((start.day - 1) * 24, end.day * 24)

    def layout() -> Dict[str, Any]:
        with _open_remote(url) as f, h5py.File(f, "r") as h:
            data = h[nc_var]
            if data.shape[0] < hours.stop:
                raise ValueError(f"{url} has only {data.shape[0]} hours")
            lat = np.asarray(h["latitude"][:], dtype="float64")
            lon = np.asarray(h["longitude"][:], dtype="float64")
            # a box from -180 has the 180 degree column at its west edge
            moved = (lon > east) | ((west == -180) & (lon == 180))
            lon = np.where(moved, lon - 360, lon)
            xs = np.flatnonzero((lon >= west) & (lon <= east))
            index = [
                np.asarray(hours),
                np.flatnonzero((lat >= south) & (lat <= north)),
                xs[np.argsort(lon[xs])],
            ]
            grid = [np.unique(i // c) for i, c in zip(index, data.chunks)]
            chunks = []
            for at in itertools.product(*grid):
                origin = tuple(int(a) * c for a, c in zip(at, data.chunks))
                info = data.id.get_chunk_info_by_coord(origin)
                chunks.append((origin, info.byte_offset, info.size))
            return {
                "index": index,
                "lat": lat[index[1]],
                "lon": lon[index[2]],
                "chunks": chunks,
                "shape": data.chunks,
                "dtype": data.dtype,
                "shuffled": data.shuffle,
                "fill": data.fillvalue,
            }

    info = _retry(layout)
    index, shape = info["index"], info["shape"]
    out: "np.ndarray[Any, Any]" = np.empty([len(i) for i in index], dtype="float32")

    with (
        requests.Session() as session,
        concurrent.futures.ThreadPoolExecutor(_READERS) as pool,
    ):

        def read(chunk: Tuple[Tuple[int, ...], int, int]) -> None:
            origin, offset, size = chunk
            raw = _retry(lambda: _read_range(session, url, offset, size))
            values = _decode_hdf5_chunk(raw, shape, info["dtype"], info["shuffled"])
            here = [
                np.flatnonzero((i >= o) & (i < o + n))
                for i, o, n in zip(index, origin, shape)
            ]
            inside = [i[h] - o for i, h, o in zip(index, here, origin)]
            out[np.ix_(*here)] = values[np.ix_(*inside)]

        list(pool.map(read, info["chunks"]))

    out[out == np.float32(info["fill"])] = np.nan
    return xr.Dataset(
        {name: (("valid_time", "latitude", "longitude"), out)},
        coords={
            "valid_time": pd.date_range(start, periods=len(hours), freq="h"),
            "latitude": info["lat"],
            "longitude": info["lon"],
        },
    )


def _save(ds: xr.Dataset, path: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    encoding: Dict[str, Dict[str, Any]] = {
        str(v): {"zlib": True, "complevel": 4, "shuffle": True} for v in ds.data_vars
    }
    encoding["valid_time"] = {"units": "seconds since 1970-01-01", "dtype": "int64"}
    try:
        # in a thread, HDF5 prints errors unless the file exists
        open(tmp, "wb").close()
        ds.to_netcdf(tmp, encoding=encoding)
        os.replace(tmp, path)
    except OSError as e:
        warnings.warn(f"Could not cache {path}: {e}")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def aws_s3_key(
    variable: str, start: dt.datetime, end: dt.datetime, area: List[float]
) -> str:
    """Cache key of one variable and month, the same in R."""
    return source_cache_key(
        {
            "source": "era5",
            "kind": "aws_s3",
            "variable": variable,
            "start": f"{start:%Y-%m-%d}",
            "end": f"{end:%Y-%m-%d}",
            "area": area,
        }
    )


def download_era5_aws_s3(
    variables: List[str],
    start_date: dt.datetime,
    end_date: dt.datetime,
    north: float,
    west: float,
    south: float,
    east: float,
    use_cache: bool = True,
) -> List[xr.Dataset]:
    """Hourly data in ERA5 units for days of one month, one dataset per variable."""
    area = _grid_area(north, west, south, east, 0.25)
    out = []
    for variable in variables:
        key = aws_s3_key(variable, start_date, end_date, area)
        cached = _cached_download(key) if use_cache else None
        if cached:
            with xr.open_dataset(cached) as ds:
                out.append(ds.load())
            continue
        _, _, nc_var, name = AWS_S3_SINGLE_VARS[variable]
        url = aws_s3_era5_url(variable, start_date.year, start_date.month)
        ds = _read_month_var(url, nc_var, name, start_date, end_date, area)
        if use_cache:
            _save(ds, str(source_cache_dir("era5") / f"{key}.nc"))
        out.append(ds)
    return out
