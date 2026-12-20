"""Shared download/filter helpers for gridded NetCDF modules."""

from __future__ import annotations

import gzip
import logging
import math
import os
import tempfile
import threading
from contextlib import contextmanager
from typing import IO, Any, Iterator, List, Optional, Sequence, Tuple, Union

import geopandas as gpd
import netCDF4
import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)

# libnetcdf is not thread-safe
NETCDF_LOCK = threading.Lock()


def split_dates(
    times: Any, units: str, calendar_name: str
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[str]]:
    """Decode CF times into (year, month, day, iso_str) arrays."""
    dates: Any = netCDF4.num2date(
        times, units=units, calendar=calendar_name, only_use_cftime_datetimes=True
    )
    years = np.asarray([d.year for d in dates], dtype=np.int64)
    months = np.asarray([d.month for d in dates], dtype=np.int64)
    days = np.asarray([d.day for d in dates], dtype=np.int64)
    iso = [f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(years, months, days)]
    return years, months, days, iso


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def validate_point(latitude: float, longitude: float) -> Tuple[float, float]:
    """Return the coordinates as floats, or raise ValueError."""
    lat, lon = float(latitude), float(longitude)
    if not -90.0 <= lat <= 90.0:
        raise ValueError(f"latitude must be between -90 and 90, got {latitude!r}")
    if not -180.0 <= lon <= 180.0:
        raise ValueError(f"longitude must be between -180 and 180, got {longitude!r}")
    return lat, lon


def validate_bbox(
    north: float, south: float, east: float, west: float
) -> Tuple[float, float, float, float]:
    """Return the bounds as floats, or raise ValueError."""
    n, s, e, w = float(north), float(south), float(east), float(west)
    for name, val, limit in (
        ("north", n, 90.0),
        ("south", s, 90.0),
        ("east", e, 180.0),
        ("west", w, 180.0),
    ):
        if not -limit <= val <= limit:
            raise ValueError(
                f"{name} must be between {-limit} and {limit}, got {val!r}"
            )
    if n <= s:
        raise ValueError(f"north ({n}) must be > south ({s})")
    if e <= w:
        raise ValueError(f"east ({e}) must be > west ({w})")
    return n, s, e, w


def clean_months(months: Optional[Sequence[int]]) -> List[int]:
    """Sorted unique months; None is all twelve."""
    out = list(range(1, 13)) if months is None else sorted({int(m) for m in months})
    if not out or out[0] < 1 or out[-1] > 12:
        raise ValueError("months must contain integers between 1 and 12.")
    return out


def filter_by_bbox(
    df: pd.DataFrame, north: float, south: float, east: float, west: float
) -> pd.DataFrame:
    """Rows inside a bounding box, edges included."""
    inside = (
        (df["latitude"] >= south)
        & (df["latitude"] <= north)
        & (df["longitude"] >= west)
        & (df["longitude"] <= east)
    )
    return pd.DataFrame(df[inside]).reset_index(drop=True)


def nearest_cell(df: pd.DataFrame, lat: float, lon: float) -> pd.DataFrame:
    """Rows of the grid cell nearest to a point by great-circle distance."""
    pts = df[["latitude", "longitude"]].drop_duplicates().astype(float)
    cells = list(pts.itertuples(index=False, name=None))
    best_lat, best_lon = cells[
        int(np.argmin([haversine_km(lat, lon, *cell) for cell in cells]))
    ]
    return pd.DataFrame(
        df[(df["latitude"] == best_lat) & (df["longitude"] == best_lon)]
    )


@contextmanager
def atomic_open(
    path: Union[str, "os.PathLike[str]"], mode: str = "wb"
) -> Iterator[IO[Any]]:
    """Write beside path; path appears only if the whole block succeeds."""
    tmp_path = f"{os.fspath(path)}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, mode) as handle:
            yield handle
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def download_and_decompress_gz(url: str, cache_dir: str) -> str:
    """Download a .nc.gz file and decompress it. Returns path to .nc file."""
    gz_name = os.path.basename(url)
    nc_name = gz_name.removesuffix(".gz")
    nc_path = os.path.join(cache_dir, nc_name)

    if os.path.isfile(nc_path) and os.path.getsize(nc_path) > 0:
        logger.info("Using cached file: %s", nc_path)
        return nc_path

    logger.info("Downloading %s ...", url)
    resp = requests.get(url, timeout=600, stream=True)
    resp.raise_for_status()
    with tempfile.TemporaryFile() as gz:
        for chunk in resp.iter_content(chunk_size=65536):
            gz.write(chunk)
        gz.seek(0)
        logger.info("Decompressing %s ...", gz_name)
        with gzip.open(gz, "rb") as fin, atomic_open(nc_path) as fout:
            while chunk := fin.read(65536):
                fout.write(chunk)
    return nc_path


def _to_wgs84(region: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if region.crs is not None and region.crs != "EPSG:4326":
        return region.to_crs("EPSG:4326")
    return region


def read_region(path: Union[str, "os.PathLike[str]"]) -> gpd.GeoDataFrame:
    """Read a local GeoJSON file in EPSG:4326."""
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"GeoJSON file not found: {path}")
    return _to_wgs84(gpd.read_file(path))


def filter_by_geojson(
    df: pd.DataFrame,
    region: Union[str, gpd.GeoDataFrame],
) -> pd.DataFrame:
    """Keep only DataFrame points inside a polygon.

    Args:
        df: DataFrame with ``latitude`` and ``longitude`` columns.
        region: GeoJSON file path or a GeoDataFrame with the polygon(s).
    """
    if isinstance(region, str):
        region = gpd.read_file(region)
    region = _to_wgs84(region)

    xmin, ymin, xmax, ymax = region.total_bounds
    df = filter_by_bbox(df, north=ymax, south=ymin, east=xmax, west=xmin)
    if df.empty:
        return df

    unique_pts = df[["latitude", "longitude"]].drop_duplicates()
    pts = gpd.GeoDataFrame(
        unique_pts,
        geometry=gpd.points_from_xy(unique_pts["longitude"], unique_pts["latitude"]),
        crs="EPSG:4326",
    )
    inside = gpd.sjoin(pts, region[["geometry"]], how="inner", predicate="within")
    mask = inside[["latitude", "longitude"]]
    return df.merge(mask, on=["latitude", "longitude"]).reset_index(drop=True)
