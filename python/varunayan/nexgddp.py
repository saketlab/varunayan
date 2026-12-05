"""NASA NEX-GDDP-CMIP6 downscaled daily climate projections (0.25-degree global).

Downloads and processes NASA Earth Exchange Global Daily Downscaled Projections
for CMIP6 (NEX-GDDP-CMIP6, Thrasher et al. 2022) at 0.25-degree (~25 km) spatial
resolution across 35 GCMs, 5 scenarios (historical, ssp126, ssp245, ssp370,
ssp585), and 9 daily surface variables.

Data are fetched anonymously (no API key or credentials required) from the AWS
Open Data Registry (``s3://nex-gddp-cmip6``), defaulting to the latest available
file version (v2.0 where available, fixing v1.x humidity, precipitation, and
temperature artifacts). When optional ``fsspec`` + ``h5netcdf`` are installed,
or when NASA NCCS THREDDS NetCDF Subset Service (NCSS) is responsive, only the
requested spatial and temporal subset is transferred; otherwise, the annual
NetCDF file is fetched over parallel HTTP Range requests from AWS S3 and sliced
locally.

Important scientific notes
--------------------------
- **Grid alignment:** NEX-GDDP-CMIP6 grid cell centers sit at half-step offsets
  (``0.125, 0.375, 0.625, 0.875`` degrees), shifted by 0.125 degrees (~14 km)
  relative to ERA5 and IMD 0.25-degree rainfall (``0.00, 0.25, 0.50, 0.75``).
  Use polygon aggregation or nearest-neighbor matching rather than exact
  coordinate joins when comparing against ERA5 or IMD.
- **Bias-correction reference:** NEX-GDDP-CMIP6 is bias-corrected against GMFD
  (Sheffield et al. 2006, 1960-2014), not ERA5 or IMD. When projecting changes
  onto ERA5 or IMD baselines, compute changes relative to NEX-GDDP historical
  rather than splicing raw ERA5 history directly onto NEX-GDDP SSP runs.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import geopandas as gpd
import netCDF4
import numpy as np
import pandas as pd
import requests

from ._geo_utils import atomic_open, filter_by_geojson, haversine_km
from .cache import get_cache_dir
from .heat_stress import (
    dewpoint_from_relative_humidity,
    heat_index,
    heat_index_risk_category,
    humidex,
    mean_radiant_temperature,
    utci,
    utci_category,
    wbgt_risk_category,
    wbgt_simple,
    wet_bulb_temperature,
)

logger = logging.getLogger(__name__)

_S3_BASE_URL = "https://nex-gddp-cmip6.s3.us-west-2.amazonaws.com"
_S3_PREFIX = "NEX-GDDP-CMIP6"
_NCCS_NCSS_BASE = "https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6"
_S3_XML_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
_UA = "varunayan"

_VALID_FREQUENCIES: Tuple[str, ...] = ("daily", "monthly", "yearly")
_VALID_VERSIONS: Tuple[str, ...] = ("latest", "v2.0", "v1.2", "v1.1", "v1.0")
_VERSION_RANK: Dict[str, int] = {"v2.0": 4, "v1.2": 3, "v1.1": 2, "v1.0": 1}

_TEMP_VARS = frozenset({"tas", "tasmax", "tasmin"})
_FLUX_VARS = frozenset({"pr"})

_SCENARIO_ALIASES: Dict[str, str] = {
    "historical": "historical",
    "ssp126": "ssp126",
    "ssp1_2_6": "ssp126",
    "ssp1-2.6": "ssp126",
    "ssp245": "ssp245",
    "ssp2_4_5": "ssp245",
    "ssp2-4.5": "ssp245",
    "ssp370": "ssp370",
    "ssp3_7_0": "ssp370",
    "ssp3-7.0": "ssp370",
    "ssp585": "ssp585",
    "ssp5_8_5": "ssp585",
    "ssp5-8.5": "ssp585",
}

# Verified against live AWS S3 index (index_md5.txt .. index_v2.0_md5.txt)
_VARIABLES_SPEC: Tuple[Tuple[str, str, str, str, str], ...] = (
    (
        "tas",
        "Daily near-surface air temperature (2m mean)",
        "K",
        "degC",
        "2m_temperature",
    ),
    (
        "tasmax",
        "Daily maximum near-surface air temperature (2m)",
        "K",
        "degC",
        "maximum_2m_temperature_since_previous_post_processing",
    ),
    (
        "tasmin",
        "Daily minimum near-surface air temperature (2m)",
        "K",
        "degC",
        "minimum_2m_temperature_since_previous_post_processing",
    ),
    (
        "pr",
        "Daily mean precipitation flux (liquid + solid)",
        "kg m-2 s-1",
        "mm/day",
        "total_precipitation",
    ),
    (
        "hurs",
        "Daily near-surface relative humidity",
        "%",
        "%",
        "relative_humidity",
    ),
    (
        "huss",
        "Daily near-surface specific humidity",
        "1",
        "kg/kg",
        "specific_humidity",
    ),
    (
        "sfcWind",
        "Daily mean near-surface wind speed (10m)",
        "m s-1",
        "m/s",
        "10m_wind_speed",
    ),
    (
        "rsds",
        "Surface downwelling shortwave radiation",
        "W m-2",
        "W/m^2",
        "surface_solar_radiation_downwards",
    ),
    (
        "rlds",
        "Surface downwelling longwave radiation",
        "W m-2",
        "W/m^2",
        "surface_thermal_radiation_downwards",
    ),
)

_SCENARIOS_SPEC: Tuple[Tuple[str, str, int, int, str], ...] = (
    (
        "historical",
        "Historical simulation forced by observed emissions",
        1950,
        2014,
        "historical",
    ),
    (
        "ssp126",
        "SSP1-2.6 low emissions (2.6 W/m^2 radiative forcing by 2100)",
        2015,
        2100,
        "ssp1_2_6",
    ),
    (
        "ssp245",
        "SSP2-4.5 intermediate emissions (4.5 W/m^2 by 2100)",
        2015,
        2100,
        "ssp2_4_5",
    ),
    (
        "ssp370",
        "SSP3-7.0 medium-high emissions (7.0 W/m^2 by 2100)",
        2015,
        2100,
        "ssp3_7_0",
    ),
    (
        "ssp585",
        "SSP5-8.5 very high emissions (8.5 W/m^2 by 2100)",
        2015,
        2100,
        "ssp5_8_5",
    ),
)

_ALL5 = "historical,ssp126,ssp245,ssp370,ssp585"
_NO370 = "historical,ssp126,ssp245,ssp585"
_H25 = "historical,ssp245,ssp585"
_H15 = "historical,ssp126,ssp585"

# (model, ensemble, grid_label, file_model, scenarios_csv, missing_vars_csv)
_MODELS_SPEC: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    ("ACCESS-CM2", "r1i1p1f1", "gn", "ACCESS-CM2", _ALL5, ""),
    ("ACCESS-ESM1-5", "r1i1p1f1", "gn", "ACCESS-ESM1-5", _ALL5, ""),
    ("BCC-CSM2-MR", "r1i1p1f1", "gn", "BCC-CSM2-MR", _ALL5, "hurs"),
    ("CESM2", "r4i1p1f1", "gn", "CESM2", _ALL5, "tasmax,tasmin"),
    ("CESM2-WACCM", "r3i1p1f1", "gn", "CESM2-WACCM", _H25, "tasmax,tasmin"),
    ("CMCC-CM2-SR5", "r1i1p1f1", "gn", "CMCC-CM2-SR5", _ALL5, ""),
    ("CMCC-ESM2", "r1i1p1f1", "gn", "CMCC-ESM2", _ALL5, ""),
    ("CNRM-CM6-1", "r1i1p1f2", "gr", "CNRM-CM6-1", _ALL5, ""),
    ("CNRM-ESM2-1", "r1i1p1f2", "gr", "CNRM-ESM2-1", _ALL5, ""),
    ("CanESM5", "r1i1p1f1", "gn", "CanESM5", _ALL5, ""),
    ("EC-Earth3", "r1i1p1f1", "gr", "EC-Earth3", _ALL5, ""),
    ("EC-Earth3-Veg-LR", "r1i1p1f1", "gr", "EC-Earth3-Veg-LR", _ALL5, ""),
    ("FGOALS-g3", "r3i1p1f1", "gn", "FGOALS-g3", _ALL5, ""),
    ("GFDL-CM4", "r1i1p1f1", "gr1", "GFDL-CM4", _H25, ""),
    ("GFDL-CM4_gr2", "r1i1p1f1", "gr2", "GFDL-CM4", _H25, ""),
    ("GFDL-ESM4", "r1i1p1f1", "gr1", "GFDL-ESM4", _ALL5, ""),
    ("GISS-E2-1-G", "r1i1p1f2", "gn", "GISS-E2-1-G", _ALL5, ""),
    ("HadGEM3-GC31-LL", "r1i1p1f3", "gn", "HadGEM3-GC31-LL", _NO370, ""),
    ("HadGEM3-GC31-MM", "r1i1p1f3", "gn", "HadGEM3-GC31-MM", _H15, ""),
    ("IITM-ESM", "r1i1p1f1", "gn", "IITM-ESM", _ALL5, "tasmax,tasmin"),
    ("INM-CM4-8", "r1i1p1f1", "gr1", "INM-CM4-8", _ALL5, ""),
    ("INM-CM5-0", "r1i1p1f1", "gr1", "INM-CM5-0", _ALL5, ""),
    ("IPSL-CM6A-LR", "r1i1p1f1", "gr", "IPSL-CM6A-LR", _ALL5, "huss"),
    ("KACE-1-0-G", "r1i1p1f1", "gr", "KACE-1-0-G", _ALL5, ""),
    ("KIOST-ESM", "r1i1p1f1", "gr1", "KIOST-ESM", _NO370, ""),
    ("MIROC-ES2L", "r1i1p1f2", "gn", "MIROC-ES2L", _ALL5, ""),
    ("MIROC6", "r1i1p1f1", "gn", "MIROC6", _ALL5, ""),
    ("MPI-ESM1-2-HR", "r1i1p1f1", "gn", "MPI-ESM1-2-HR", _ALL5, ""),
    ("MPI-ESM1-2-LR", "r1i1p1f1", "gn", "MPI-ESM1-2-LR", _ALL5, ""),
    ("MRI-ESM2-0", "r1i1p1f1", "gn", "MRI-ESM2-0", _ALL5, ""),
    ("NESM3", "r1i1p1f1", "gn", "NESM3", _NO370, "hurs,huss"),
    ("NorESM2-LM", "r1i1p1f1", "gn", "NorESM2-LM", _ALL5, ""),
    ("NorESM2-MM", "r1i1p1f1", "gn", "NorESM2-MM", _ALL5, ""),
    ("TaiESM1", "r1i1p1f1", "gn", "TaiESM1", _ALL5, ""),
    ("UKESM1-0-LL", "r1i1p1f2", "gn", "UKESM1-0-LL", _ALL5, ""),
)

_VAR_LOWER_MAP: Dict[str, str] = {row[0].lower(): row[0] for row in _VARIABLES_SPEC}
_MODEL_LOWER_MAP: Dict[str, Tuple[str, str, str, str, str, str]] = {
    row[0].lower(): row for row in _MODELS_SPEC
}
_SCENARIO_BOUNDS: Dict[str, Tuple[int, int]] = {
    row[0]: (row[2], row[3]) for row in _SCENARIOS_SPEC
}

# In-memory cache of S3 directory listings: (model, scenario, variable) -> {year: {ver: key}}
_S3_LISTING_CACHE: Dict[Tuple[str, str, str], Dict[int, Dict[str, str]]] = {}

_FNAME_YEAR_VER_RE = re.compile(r"_(\d{4})(?:_(v\d+\.\d+))?\.nc$")


def list_nexgddp_variables() -> pd.DataFrame:
    """Return the 9 daily surface variables in NASA NEX-GDDP-CMIP6."""
    return pd.DataFrame(
        _VARIABLES_SPEC,
        columns=["variable", "description", "raw_unit", "unit", "era5_equivalent"],
    )


def list_nexgddp_scenarios() -> pd.DataFrame:
    """Return the 5 scenarios (historical + 4 SSPs) in NASA NEX-GDDP-CMIP6."""
    return pd.DataFrame(
        _SCENARIOS_SPEC,
        columns=["scenario", "description", "start_year", "end_year", "cds_equivalent"],
    )


def list_nexgddp_models() -> pd.DataFrame:
    """Return all 35 GCMs in NASA NEX-GDDP-CMIP6 with ensemble and availability."""
    return pd.DataFrame(
        _MODELS_SPEC,
        columns=[
            "model",
            "ensemble",
            "grid_label",
            "file_model",
            "scenarios",
            "missing_variables",
        ],
    )


def _as_str_list(x: Union[str, Sequence[str]], name: str) -> List[str]:
    if isinstance(x, str):
        vals = [x]
    else:
        vals = list(x)
    if not vals or any(not isinstance(v, str) or not v.strip() for v in vals):
        raise ValueError(f"{name} must be a non-empty string or sequence of strings.")
    return [v.strip() for v in vals]


def _normalize_variable(var: str) -> str:
    key = var.strip().lower()
    if key not in _VAR_LOWER_MAP:
        valid = ", ".join(r[0] for r in _VARIABLES_SPEC)
        raise ValueError(
            f"Unknown NEX-GDDP-CMIP6 variable: '{var}'. Valid variables: {valid}"
        )
    return _VAR_LOWER_MAP[key]


def _normalize_scenario(scen: str) -> str:
    key = scen.strip().lower()
    if key not in _SCENARIO_ALIASES:
        valid = ", ".join(r[0] for r in _SCENARIOS_SPEC)
        raise ValueError(
            f"Unknown NEX-GDDP-CMIP6 scenario: '{scen}'. Valid scenarios: {valid}"
        )
    return _SCENARIO_ALIASES[key]


def _normalize_model(model: str) -> str:
    key = model.strip().lower()
    if key not in _MODEL_LOWER_MAP:
        raise ValueError(
            f"Unknown NEX-GDDP-CMIP6 model: '{model}'. "
            "Use list_nexgddp_models() to see all 35 available models."
        )
    return _MODEL_LOWER_MAP[key][0]


def _validate_inputs(
    variables: Union[str, Sequence[str]],
    scenario: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: int,
    end_year: int,
    months: Optional[Sequence[int]] = None,
    frequency: str = "daily",
    version: str = "latest",
) -> Dict[str, Any]:
    vars_norm = list(
        dict.fromkeys(
            _normalize_variable(v) for v in _as_str_list(variables, "variables")
        )
    )
    scens_norm = list(
        dict.fromkeys(
            _normalize_scenario(s) for s in _as_str_list(scenario, "scenario")
        )
    )
    models_norm = list(
        dict.fromkeys(_normalize_model(m) for m in _as_str_list(model, "model"))
    )

    if isinstance(start_year, bool) or isinstance(end_year, bool):
        raise ValueError("start_year and end_year must be integers.")
    sy, ey = int(start_year), int(end_year)
    if sy > ey:
        raise ValueError(f"start_year ({sy}) must be <= end_year ({ey}).")

    if frequency not in _VALID_FREQUENCIES:
        raise ValueError(
            f"frequency must be one of {_VALID_FREQUENCIES}, got {frequency!r}"
        )
    if version not in _VALID_VERSIONS:
        raise ValueError(f"version must be one of {_VALID_VERSIONS}, got {version!r}")

    if months is None:
        months_clean = list(range(1, 13))
    else:
        months_clean = sorted({int(m) for m in months})
        if not months_clean or any(m < 1 or m > 12 for m in months_clean):
            raise ValueError("months must contain integers in 1..12.")

    # Validate year ranges per scenario
    for s in scens_norm:
        lo, hi = _SCENARIO_BOUNDS[s]
        if sy < lo or ey > hi:
            raise ValueError(
                f"Years {sy}-{ey} outside valid range {lo}-{hi} for scenario '{s}'."
            )

    # Validate per-model scenario and variable availability
    for m in models_norm:
        row = _MODEL_LOWER_MAP[m.lower()]
        avail_scens = set(row[4].split(","))
        missing_vars = set(row[5].split(",")) if row[5] else set()
        for s in scens_norm:
            if s not in avail_scens:
                raise ValueError(
                    f"Scenario '{s}' is not available for model '{m}'. "
                    f"Available scenarios for {m}: {sorted(avail_scens)}"
                )
        for v in vars_norm:
            if v in missing_vars:
                raise ValueError(
                    f"Variable '{v}' is not available for model '{m}' "
                    f"(missing variables: {sorted(missing_vars)})."
                )

    return {
        "variables": vars_norm,
        "scenarios": scens_norm,
        "models": models_norm,
        "years": list(range(sy, ey + 1)),
        "months": months_clean,
        "frequency": frequency,
        "version": version,
    }


def _validate_bbox(
    north: float, south: float, east: float, west: float
) -> Tuple[float, float, float, float]:
    n, s, e, w = float(north), float(south), float(east), float(west)
    if not (
        math.isfinite(n)
        and math.isfinite(s)
        and math.isfinite(e)
        and math.isfinite(w)
        and -90.0 <= s < n <= 90.0
        and -180.0 <= w < e <= 180.0
    ):
        raise ValueError(
            "Invalid bounding box: require -90 <= south < north <= 90 and "
            "-180 <= west < east <= 180."
        )
    return n, s, e, w


def _list_s3_keys(
    model: str, scenario: str, variable: str, timeout: int = 30
) -> Dict[int, Dict[str, str]]:
    """List available annual NetCDF S3 keys for (model, scenario, variable)."""
    cache_key = (model, scenario, variable)
    if cache_key in _S3_LISTING_CACHE:
        return _S3_LISTING_CACHE[cache_key]

    row = _MODEL_LOWER_MAP[model.lower()]
    ensemble = row[1]
    prefix = f"{_S3_PREFIX}/{model}/{scenario}/{ensemble}/{variable}/"

    year_map: Dict[int, Dict[str, str]] = {}
    continuation: Optional[str] = None
    while True:
        params: Dict[str, str] = {"list-type": "2", "prefix": prefix}
        if continuation:
            params["continuation-token"] = continuation
        resp = requests.get(
            _S3_BASE_URL + "/",
            params=params,
            headers={"User-Agent": _UA},
            timeout=timeout,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        for el in root.findall("s3:Contents/s3:Key", _S3_XML_NS):
            key = el.text or ""
            m = _FNAME_YEAR_VER_RE.search(key)
            if not m:
                continue
            yr = int(m.group(1))
            ver = m.group(2) if m.group(2) else "v1.0"
            year_map.setdefault(yr, {})[ver] = key
        is_trunc = root.find("s3:IsTruncated", _S3_XML_NS)
        if is_trunc is not None and (is_trunc.text or "").lower() == "true":
            tok = root.find("s3:NextContinuationToken", _S3_XML_NS)
            if tok is None or not tok.text:
                break
            continuation = tok.text
        else:
            break

    _S3_LISTING_CACHE[cache_key] = year_map
    return year_map


def _resolve_s3_key(
    model: str,
    scenario: str,
    variable: str,
    year: int,
    version: str = "latest",
    timeout: int = 30,
) -> Tuple[str, str]:
    """Return ``(s3_key, resolved_version)`` for one annual NEX-GDDP file."""
    year_map = _list_s3_keys(model, scenario, variable, timeout=timeout)
    if year not in year_map:
        raise FileNotFoundError(
            f"No NEX-GDDP-CMIP6 file found on AWS S3 for "
            f"{model}/{scenario}/{variable} in year {year}."
        )
    avail = year_map[year]
    if version == "latest":
        best_ver = max(avail.keys(), key=lambda v: _VERSION_RANK.get(v, 0))
        return avail[best_ver], best_ver
    if version not in avail:
        raise FileNotFoundError(
            f"Version '{version}' not found for {model}/{scenario}/{variable} "
            f"({year}). Available versions: {sorted(avail.keys())}"
        )
    return avail[version], version


def _s3_url_from_key(s3_key: str) -> str:
    return f"{_S3_BASE_URL}/{s3_key}"


def _nccs_ncss_url_from_key(s3_key: str) -> str:
    # S3 key starts with "NEX-GDDP-CMIP6/<model>/..."
    rel = (
        s3_key[len(_S3_PREFIX) + 1 :] if s3_key.startswith(_S3_PREFIX + "/") else s3_key
    )
    return f"{_NCCS_NCSS_BASE}/{rel}"


def _decode_nc_dates(
    ds: netCDF4.Dataset, fallback_year: int
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[str]]:
    """Decode CF time coordinate into (year, month, day, iso_str) arrays."""
    tvar = ds.variables["time"]
    n_t = len(tvar)
    units = getattr(tvar, "units", None)
    calendar = getattr(tvar, "calendar", "standard")
    if units:
        try:
            dates_raw: Any = netCDF4.num2date(
                tvar[:], units=units, calendar=calendar, only_use_cftime_datetimes=True
            )
            dates_list = list(dates_raw)
            years = np.array([int(d.year) for d in dates_list], dtype=int)
            months = np.array([int(d.month) for d in dates_list], dtype=int)
            days = np.array([int(d.day) for d in dates_list], dtype=int)
            iso = [f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(years, months, days)]
            return years, months, days, iso
        except Exception:
            pass

    # Deterministic calendar fallback for annual files
    if n_t == 360:
        idx = np.arange(360)
        months = (idx // 30) + 1
        days = (idx % 30) + 1
        years = np.full(360, fallback_year, dtype=int)
    else:
        is_leap = n_t == 366
        mlens = [31, 29 if is_leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        m_list: List[int] = []
        d_list: List[int] = []
        for m_i, ml in enumerate(mlens, start=1):
            m_list.extend([m_i] * ml)
            d_list.extend(range(1, ml + 1))
        months = np.array(m_list[:n_t], dtype=int)
        days = np.array(d_list[:n_t], dtype=int)
        years = np.full(n_t, fallback_year, dtype=int)
    iso = [f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(years, months, days)]
    return years, months, days, iso


def _lon_ranges_0_360(west: float, east: float) -> List[Tuple[float, float]]:
    """Map [-180, 180] longitude bounds into one or two [0, 360] intervals."""
    if west >= 0.0:
        return [(west, east)]
    if east <= 0.0:
        return [(west + 360.0, east + 360.0)]
    # Crosses prime meridian (west < 0 < east)
    return [(west + 360.0, 360.0), (0.0, east)]


def _convert_values(arr: np.ndarray, variable: str, convert_units: bool) -> np.ndarray:
    if not convert_units:
        return arr
    if variable in _TEMP_VARS:
        res: np.ndarray = arr - 273.15
        return res
    if variable in _FLUX_VARS:
        res_flux: np.ndarray = arr * 86400.0
        return res_flux
    return arr


def _extract_from_nc_dataset(
    ds: netCDF4.Dataset,
    variable: str,
    model: str,
    scenario: str,
    year: int,
    months: Sequence[int],
    north: float,
    south: float,
    east: float,
    west: float,
    convert_units: bool,
) -> pd.DataFrame:
    """Slice a single annual NetCDF4 dataset over bbox + months into tidy DataFrame."""
    lats = np.asarray(ds.variables["lat"][:], dtype=float)
    lons_raw = np.asarray(ds.variables["lon"][:], dtype=float)
    lons_norm = np.where(lons_raw > 180.0, lons_raw - 360.0, lons_raw)

    lat_idx = np.where((lats >= south) & (lats <= north))[0]
    lon_idx = np.where((lons_norm >= west) & (lons_norm <= east))[0]
    if len(lat_idx) == 0 or len(lon_idx) == 0:
        return pd.DataFrame(
            columns=[
                "date",
                "year",
                "month",
                "day",
                "latitude",
                "longitude",
                "model",
                "scenario",
                "variable",
                "value",
            ]
        )

    years_arr, months_arr, days_arr, iso_list = _decode_nc_dates(ds, year)
    month_set = set(months)
    t_idx = np.where(np.isin(months_arr, list(month_set)))[0]
    if len(t_idx) == 0:
        return pd.DataFrame(
            columns=[
                "date",
                "year",
                "month",
                "day",
                "latitude",
                "longitude",
                "model",
                "scenario",
                "variable",
                "value",
            ]
        )

    v = ds.variables[variable]
    # Slice contiguous latitude range and split longitude ranges if prime-meridian crossing
    lat_sl = slice(int(lat_idx[0]), int(lat_idx[-1]) + 1)
    # Split lon_idx into contiguous runs so NetCDF hyperslab reads stay fast
    splits = np.where(np.diff(lon_idx) > 1)[0] + 1
    lon_runs = np.split(lon_idx, splits)

    t_cont_start, t_cont_end = int(t_idx[0]), int(t_idx[-1]) + 1
    t_rel = t_idx - t_cont_start

    blocks: List[np.ndarray] = []
    sel_lons_parts: List[np.ndarray] = []
    for run in lon_runs:
        lon_sl = slice(int(run[0]), int(run[-1]) + 1)
        raw = v[t_cont_start:t_cont_end, lat_sl, lon_sl]
        arr = np.ma.filled(raw, np.nan).astype(np.float64)
        arr = arr[t_rel, :, :]
        blocks.append(arr)
        sel_lons_parts.append(lons_norm[run])

    data = np.concatenate(blocks, axis=2) if len(blocks) > 1 else blocks[0]
    sel_lats = lats[lat_idx]
    sel_lons = (
        np.concatenate(sel_lons_parts) if len(sel_lons_parts) > 1 else sel_lons_parts[0]
    )

    # Filter out extreme sentinel fill values (e.g., 1e20)
    data = np.where(np.abs(data) > 1e15, np.nan, data)
    data = _convert_values(data, variable, convert_units)

    n_t, n_lat, n_lon = data.shape
    flat = data.ravel()
    valid = ~np.isnan(flat)
    if not np.any(valid):
        return pd.DataFrame(
            columns=[
                "date",
                "year",
                "month",
                "day",
                "latitude",
                "longitude",
                "model",
                "scenario",
                "variable",
                "value",
            ]
        )

    t_grid = np.repeat(np.arange(n_t), n_lat * n_lon)[valid]
    lat_grid = np.tile(np.repeat(sel_lats, n_lon), n_t)[valid]
    lon_grid = np.tile(sel_lons, n_t * n_lat)[valid]

    sel_years = years_arr[t_idx]
    sel_months = months_arr[t_idx]
    sel_days = days_arr[t_idx]
    sel_iso = np.array([iso_list[i] for i in t_idx])

    return pd.DataFrame(
        {
            "date": sel_iso[t_grid],
            "year": sel_years[t_grid],
            "month": sel_months[t_grid],
            "day": sel_days[t_grid],
            "latitude": np.round(lat_grid, 4),
            "longitude": np.round(lon_grid, 4),
            "model": model,
            "scenario": scenario,
            "variable": variable,
            "value": flat[valid],
        }
    )


def _try_fsspec_h5netcdf(
    s3_url: str,
    variable: str,
    model: str,
    scenario: str,
    year: int,
    months: Sequence[int],
    north: float,
    south: float,
    east: float,
    west: float,
    convert_units: bool,
) -> Optional[pd.DataFrame]:
    """Optional fast path: HTTP byte-range chunked slicing via fsspec + h5netcdf."""
    try:
        import fsspec  # type: ignore[import-not-found]
        import xarray as xr
    except ImportError:
        return None
    try:
        with fsspec.open(s3_url, mode="rb") as fobj:
            with xr.open_dataset(fobj, engine="h5netcdf", decode_times=False) as ds:
                lats = np.asarray(ds["lat"].values, dtype=float)
                lons_raw = np.asarray(ds["lon"].values, dtype=float)
                lons_norm = np.where(lons_raw > 180.0, lons_raw - 360.0, lons_raw)
                lat_idx = np.where((lats >= south) & (lats <= north))[0]
                lon_idx = np.where((lons_norm >= west) & (lons_norm <= east))[0]
                if len(lat_idx) == 0 or len(lon_idx) == 0:
                    return pd.DataFrame(
                        columns=[
                            "date",
                            "year",
                            "month",
                            "day",
                            "latitude",
                            "longitude",
                            "model",
                            "scenario",
                            "variable",
                            "value",
                        ]
                    )
                t_vals = ds["time"].values
                t_units = ds["time"].attrs.get("units", "")
                t_cal = ds["time"].attrs.get("calendar", "standard")
                cft_raw: Any = netCDF4.num2date(
                    t_vals,
                    units=t_units,
                    calendar=t_cal,
                    only_use_cftime_datetimes=True,
                )
                cft_list = list(cft_raw)
                years_arr = np.array([int(d.year) for d in cft_list], dtype=int)
                months_arr = np.array([int(d.month) for d in cft_list], dtype=int)
                days_arr = np.array([int(d.day) for d in cft_list], dtype=int)
                iso_arr = np.array(
                    [
                        f"{y:04d}-{m:02d}-{d:02d}"
                        for y, m, d in zip(years_arr, months_arr, days_arr)
                    ]
                )
                t_idx = np.where(np.isin(months_arr, list(months)))[0]
                if len(t_idx) == 0:
                    return pd.DataFrame(
                        columns=[
                            "date",
                            "year",
                            "month",
                            "day",
                            "latitude",
                            "longitude",
                            "model",
                            "scenario",
                            "variable",
                            "value",
                        ]
                    )
                sub: np.ndarray = np.asarray(
                    ds[variable].isel(time=t_idx, lat=lat_idx, lon=lon_idx).values,
                    dtype=np.float64,
                )
                sub = np.where(np.abs(sub) > 1e15, np.nan, sub)
                sub = _convert_values(sub, variable, convert_units)
                n_t, n_lat, n_lon = sub.shape
                flat = sub.ravel()
                valid = ~np.isnan(flat)
                t_grid = np.repeat(np.arange(n_t), n_lat * n_lon)[valid]
                lat_grid = np.tile(np.repeat(lats[lat_idx], n_lon), n_t)[valid]
                lon_grid = np.tile(lons_norm[lon_idx], n_t * n_lat)[valid]
                return pd.DataFrame(
                    {
                        "date": iso_arr[t_idx][t_grid],
                        "year": years_arr[t_idx][t_grid],
                        "month": months_arr[t_idx][t_grid],
                        "day": days_arr[t_idx][t_grid],
                        "latitude": np.round(lat_grid, 4),
                        "longitude": np.round(lon_grid, 4),
                        "model": model,
                        "scenario": scenario,
                        "variable": variable,
                        "value": flat[valid],
                    }
                )
    except Exception as exc:
        logger.debug("fsspec/h5netcdf partial read fell back: %s", exc)
        return None


def _try_nccs_ncss_subset(
    s3_key: str,
    variable: str,
    model: str,
    scenario: str,
    year: int,
    months: Sequence[int],
    north: float,
    south: float,
    east: float,
    west: float,
    convert_units: bool,
    timeout: int = 20,
) -> Optional[pd.DataFrame]:
    """Fast path: server-side NetCDF4 spatial+temporal subsetting via NASA NCCS NCSS."""
    ncss_url = _nccs_ncss_url_from_key(s3_key)
    m_min, m_max = min(months), max(months)
    # Use a conservative month-end day (31 handled gracefully or full year if month 12)
    params: Dict[str, Any] = {
        "var": variable,
        "north": min(90.0, north + 0.25),
        "south": max(-60.0, south - 0.25),
        "west": max(-180.0, west - 0.25),
        "east": min(180.0, east + 0.25),
        "accept": "netcdf4",
    }
    if m_min > 1 or m_max < 12:
        params["time_start"] = f"{year:04d}-{m_min:02d}-01T00:00:00Z"
        end_day = 28 if m_max == 2 else (30 if m_max in (4, 6, 9, 11) else 31)
        if m_max == 2 and (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
            end_day = 29
        params["time_end"] = f"{year:04d}-{m_max:02d}-{end_day:02d}T23:59:59Z"

    try:
        resp = requests.get(
            ncss_url,
            params=params,
            headers={"User-Agent": _UA},
            timeout=min(timeout, 20),
        )
        if resp.status_code != 200 or len(resp.content) < 512:
            logger.debug(
                "NASA NCCS NCSS returned HTTP %s; falling back to AWS S3.",
                resp.status_code,
            )
            return None
        with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as tf:
            tf.write(resp.content)
            tmp_path = tf.name
        try:
            with netCDF4.Dataset(tmp_path) as ds:
                return _extract_from_nc_dataset(
                    ds,
                    variable,
                    model,
                    scenario,
                    year,
                    months,
                    north,
                    south,
                    east,
                    west,
                    convert_units,
                )
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    except Exception as exc:
        logger.debug("NASA NCCS NCSS failed (%s); falling back to AWS S3.", exc)
        return None


def _download_file_parallel_ranges(
    url: str,
    dest_path: Path,
    timeout: int = 300,
    n_workers: int = 8,
    retry_attempts: int = 3,
) -> None:
    """Download a file from S3 using parallel HTTP Range requests (pure requests)."""
    head = requests.head(url, headers={"User-Agent": _UA}, timeout=min(timeout, 30))
    head.raise_for_status()
    total_size = int(head.headers.get("Content-Length", "0"))
    accepts_ranges = head.headers.get("Accept-Ranges", "").lower() == "bytes"

    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")

    if not accepts_ranges or total_size < 4 * 1024 * 1024 or n_workers <= 1:
        # Simple streaming download for small files or servers without Range support
        with requests.get(
            url, headers={"User-Agent": _UA}, stream=True, timeout=timeout
        ) as resp:
            resp.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
        os.replace(tmp_path, dest_path)
        return

    chunk_size = math.ceil(total_size / n_workers)
    ranges = [
        (i * chunk_size, min((i + 1) * chunk_size - 1, total_size - 1))
        for i in range(n_workers)
        if i * chunk_size < total_size
    ]

    # Pre-allocate destination temp file
    with open(tmp_path, "wb") as f:
        f.truncate(total_size)

    def _fetch_range(byte_range: Tuple[int, int]) -> None:
        start, end = byte_range
        last_exc: Optional[Exception] = None
        for attempt in range(retry_attempts + 1):
            try:
                r = requests.get(
                    url,
                    headers={"User-Agent": _UA, "Range": f"bytes={start}-{end}"},
                    stream=True,
                    timeout=timeout,
                )
                r.raise_for_status()
                buf = bytearray()
                for part in r.iter_content(chunk_size=512 * 1024):
                    if part:
                        buf.extend(part)
                expected = end - start + 1
                if len(buf) != expected:
                    raise IOError(
                        f"Short range read: got {len(buf)}, expected {expected}"
                    )
                with open(tmp_path, "r+b") as fh:
                    fh.seek(start)
                    fh.write(buf)
                return
            except Exception as exc:
                last_exc = exc
                if attempt < retry_attempts:
                    time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(
            f"Range download failed for bytes {start}-{end}: {last_exc}"
        ) from last_exc

    try:
        with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
            list(pool.map(_fetch_range, ranges))
        os.replace(tmp_path, dest_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _nexgddp_cache_path(params: Dict[str, Any]) -> Path:
    cache_dir = get_cache_dir() / "nexgddp"
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(
        json.dumps(params, sort_keys=True, default=str).encode(),
        usedforsecurity=False,
    ).hexdigest()
    return cache_dir / f"nexgddp_{digest}.csv.gz"


def _fetch_single_year(
    model: str,
    scenario: str,
    variable: str,
    year: int,
    months: Sequence[int],
    north: float,
    south: float,
    east: float,
    west: float,
    version: str,
    convert_units: bool,
    use_cache: bool,
    timeout: int,
    retry_attempts: int,
    n_workers: int = 8,
) -> pd.DataFrame:
    """Fetch and slice a single annual NEX-GDDP-CMIP6 file."""
    cache_params = {
        "source": "nexgddp",
        "model": model,
        "scenario": scenario,
        "variable": variable,
        "year": year,
        "months": list(months),
        "bbox": [round(north, 4), round(south, 4), round(east, 4), round(west, 4)],
        "version": version,
        "convert_units": convert_units,
    }
    cache_file = _nexgddp_cache_path(cache_params)
    if use_cache and cache_file.is_file():
        logger.info(
            "Loading NEX-GDDP-CMIP6 %s (%s/%s/%d) from cache.",
            variable,
            model,
            scenario,
            year,
        )
        return pd.read_csv(cache_file, dtype={"date": str})

    s3_key, resolved_ver = _resolve_s3_key(
        model, scenario, variable, year, version=version, timeout=min(timeout, 30)
    )
    s3_url = _s3_url_from_key(s3_key)
    logger.info(
        "Fetching NEX-GDDP-CMIP6 %s | %s | %s | %d (%s)",
        variable,
        model,
        scenario,
        year,
        resolved_ver,
    )

    # 1. Fast path: fsspec + h5netcdf byte-range read directly on S3 (if installed)
    df = _try_fsspec_h5netcdf(
        s3_url,
        variable,
        model,
        scenario,
        year,
        months,
        north,
        south,
        east,
        west,
        convert_units,
    )

    # 2. Fast path: NASA NCCS THREDDS NCSS server-side spatial+temporal subsetting
    if df is None:
        df = _try_nccs_ncss_subset(
            s3_key,
            variable,
            model,
            scenario,
            year,
            months,
            north,
            south,
            east,
            west,
            convert_units,
            timeout=timeout,
        )

    # 3. Guaranteed rock-solid path: AWS S3 parallel HTTP-range download + local netCDF4 slice
    if df is None:
        with tempfile.TemporaryDirectory(prefix="varunayan_nexgddp_") as tmp_dir:
            local_nc = Path(tmp_dir) / os.path.basename(s3_key)
            _download_file_parallel_ranges(
                s3_url,
                local_nc,
                timeout=timeout,
                n_workers=n_workers,
                retry_attempts=retry_attempts,
            )
            with netCDF4.Dataset(str(local_nc)) as ds:
                df = _extract_from_nc_dataset(
                    ds,
                    variable,
                    model,
                    scenario,
                    year,
                    months,
                    north,
                    south,
                    east,
                    west,
                    convert_units,
                )

    if use_cache:
        with atomic_open(cache_file, "wb") as fh:
            df.to_csv(fh, index=False, compression="gzip")

    return df


def _aggregate_frequency(df: pd.DataFrame, frequency: str) -> pd.DataFrame:
    if df.empty or frequency == "daily":
        return df
    if frequency == "monthly":
        group_cols = [
            "year",
            "month",
            "latitude",
            "longitude",
            "model",
            "scenario",
            "variable",
        ]
    elif frequency == "yearly":
        group_cols = ["year", "latitude", "longitude", "model", "scenario", "variable"]
    else:
        raise ValueError(f"Unsupported frequency: {frequency!r}")
    agg = df.groupby(group_cols, as_index=False, sort=True)["value"].mean()
    return pd.DataFrame(agg)


def _fetch_nexgddp(
    parsed: Dict[str, Any],
    north: float,
    south: float,
    east: float,
    west: float,
    convert_units: bool,
    use_cache: bool,
    timeout: int,
    retry_attempts: int,
) -> pd.DataFrame:
    frames: List[pd.DataFrame] = []
    for mdl in parsed["models"]:
        for scen in parsed["scenarios"]:
            for var in parsed["variables"]:
                for yr in parsed["years"]:
                    df = _fetch_single_year(
                        model=mdl,
                        scenario=scen,
                        variable=var,
                        year=yr,
                        months=parsed["months"],
                        north=north,
                        south=south,
                        east=east,
                        west=west,
                        version=parsed["version"],
                        convert_units=convert_units,
                        use_cache=use_cache,
                        timeout=timeout,
                        retry_attempts=retry_attempts,
                    )
                    frames.append(df)
    if not frames:
        return pd.DataFrame(
            columns=[
                "date",
                "year",
                "month",
                "day",
                "latitude",
                "longitude",
                "model",
                "scenario",
                "variable",
                "value",
            ]
        )
    out = pd.concat(frames, ignore_index=True)
    return _aggregate_frequency(out, parsed["frequency"])


def nexgddp_bbox(
    variables: Union[str, Sequence[str]],
    scenario: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: int,
    end_year: int,
    north: float,
    south: float,
    east: float,
    west: float,
    months: Optional[Sequence[int]] = None,
    frequency: str = "daily",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections for a bounding box."""
    parsed = _validate_inputs(
        variables, scenario, model, start_year, end_year, months, frequency, version
    )
    n, s, e, w = _validate_bbox(north, south, east, west)
    df = _fetch_nexgddp(
        parsed, n, s, e, w, convert_units, use_cache, timeout, retry_attempts
    )
    if df.empty:
        return df
    df = df[
        (df["latitude"] >= s)
        & (df["latitude"] <= n)
        & (df["longitude"] >= w)
        & (df["longitude"] <= e)
    ]
    return df.reset_index(drop=True)


def nexgddp_geojson(
    variables: Union[str, Sequence[str]],
    scenario: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: int,
    end_year: int,
    geojson_file: Union[str, os.PathLike[str]],
    months: Optional[Sequence[int]] = None,
    frequency: str = "daily",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections for a GeoJSON polygon."""
    parsed = _validate_inputs(
        variables, scenario, model, start_year, end_year, months, frequency, version
    )
    path_str = os.fspath(geojson_file)
    if not os.path.isfile(path_str):
        raise FileNotFoundError(f"GeoJSON file not found: {path_str}")

    region = gpd.read_file(path_str)
    if region.crs is not None and region.crs != "EPSG:4326":
        region = region.to_crs("EPSG:4326")
    xmin, ymin, xmax, ymax = region.total_bounds
    n = min(90.0, float(ymax) + 0.3)
    s = max(-90.0, float(ymin) - 0.3)
    e = min(180.0, float(xmax) + 0.3)
    w = max(-180.0, float(xmin) - 0.3)

    df = _fetch_nexgddp(
        parsed, n, s, e, w, convert_units, use_cache, timeout, retry_attempts
    )
    if df.empty:
        return df
    return filter_by_geojson(df, region).reset_index(drop=True)


def nexgddp_point(
    variables: Union[str, Sequence[str]],
    scenario: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: int,
    end_year: int,
    latitude: float,
    longitude: float,
    months: Optional[Sequence[int]] = None,
    frequency: str = "daily",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections at the nearest grid cell."""
    parsed = _validate_inputs(
        variables, scenario, model, start_year, end_year, months, frequency, version
    )
    lat = float(latitude)
    lon = float(longitude)
    if not (
        math.isfinite(lat)
        and -90.0 <= lat <= 90.0
        and math.isfinite(lon)
        and -180.0 <= lon <= 180.0
    ):
        raise ValueError(
            "Invalid coordinates: latitude must be in [-90, 90] and longitude in [-180, 180]."
        )

    n = min(90.0, lat + 0.5)
    s = max(-90.0, lat - 0.5)
    e = min(180.0, lon + 0.5)
    w = max(-180.0, lon - 0.5)

    df = _fetch_nexgddp(
        parsed, n, s, e, w, convert_units, use_cache, timeout, retry_attempts
    )
    if df.empty:
        return df

    pts = df[["latitude", "longitude"]].drop_duplicates().reset_index(drop=True)
    dists = [
        haversine_km(lat, lon, float(plat), float(plon))
        for plat, plon in zip(
            pts["latitude"].to_numpy(dtype=float),
            pts["longitude"].to_numpy(dtype=float),
        )
    ]
    best = pts.iloc[int(np.argmin(dists))]
    out = df[
        (df["latitude"] == best["latitude"]) & (df["longitude"] == best["longitude"])
    ]
    return pd.DataFrame(out.reset_index(drop=True))


def nexgddp_heat_stress(
    data: Optional[pd.DataFrame] = None,
    scenario: Optional[Union[str, Sequence[str]]] = None,
    model: Optional[Union[str, Sequence[str]]] = None,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    north: Optional[float] = None,
    south: Optional[float] = None,
    east: Optional[float] = None,
    west: Optional[float] = None,
    geojson_file: Optional[Union[str, os.PathLike[str]]] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    months: Optional[Sequence[int]] = None,
    solar_load: bool = False,
    version: str = "latest",
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Compute daily heat-stress indices from NASA NEX-GDDP-CMIP6 projections.

    Computes Stull wet-bulb temperature, NWS heat index, simple WBGT, Humidex,
    and (when ``sfcWind`` is available) UTCI from daily-mean near-surface air
    temperature (``tas``) and relative humidity (``hurs``), with optional
    shortwave solar load (``rsds``) for outdoor mean radiant temperature.

    Pass either a tidy DataFrame returned by :func:`nexgddp_bbox` /
    :func:`nexgddp_geojson` / :func:`nexgddp_point` (via ``data``), or provide
    scenario/model/year/region arguments to download the required variables
    automatically.

    Note:
        Uses daily-mean ``tas`` paired with daily-mean ``hurs`` (do not pair
        ``tasmax`` with daily-mean ``hurs``, which overstates afternoon peak
        wet-bulb temperature). Defaults to ``version="latest"`` (v2.0) to avoid
        v1.0 humidity artifacts.
    """
    if data is None:
        if scenario is None or model is None or start_year is None or end_year is None:
            raise ValueError(
                "Provide either `data` or (`scenario`, `model`, `start_year`, `end_year`)."
            )
        req_vars = ["tas", "hurs", "sfcWind"] + (["rsds"] if solar_load else [])
        if geojson_file is not None:
            data = nexgddp_geojson(
                variables=req_vars,
                scenario=scenario,
                model=model,
                start_year=start_year,
                end_year=end_year,
                geojson_file=geojson_file,
                months=months,
                frequency="daily",
                version=version,
                convert_units=True,
                use_cache=use_cache,
                timeout=timeout,
                retry_attempts=retry_attempts,
            )
        elif latitude is not None and longitude is not None:
            data = nexgddp_point(
                variables=req_vars,
                scenario=scenario,
                model=model,
                start_year=start_year,
                end_year=end_year,
                latitude=latitude,
                longitude=longitude,
                months=months,
                frequency="daily",
                version=version,
                convert_units=True,
                use_cache=use_cache,
                timeout=timeout,
                retry_attempts=retry_attempts,
            )
        elif all(v is not None for v in (north, south, east, west)):
            data = nexgddp_bbox(
                variables=req_vars,
                scenario=scenario,
                model=model,
                start_year=start_year,
                end_year=end_year,
                north=float(north),  # type: ignore[arg-type]
                south=float(south),  # type: ignore[arg-type]
                east=float(east),  # type: ignore[arg-type]
                west=float(west),  # type: ignore[arg-type]
                months=months,
                frequency="daily",
                version=version,
                convert_units=True,
                use_cache=use_cache,
                timeout=timeout,
                retry_attempts=retry_attempts,
            )
        else:
            raise ValueError(
                "Specify a region via `geojson_file`, (`north`, `south`, `east`, `west`), "
                "or (`latitude`, `longitude`)."
            )

    if data.empty:
        return pd.DataFrame()

    required_cols = {"variable", "value", "latitude", "longitude"}
    missing_cols = required_cols - set(data.columns)
    if missing_cols:
        raise ValueError(
            f"Input data is missing required columns: {sorted(missing_cols)}"
        )

    present_vars = set(data["variable"].unique())
    if not {"tas", "hurs"}.issubset(present_vars):
        raise ValueError(
            "nexgddp_heat_stress requires at least 'tas' and 'hurs' in data; "
            f"found {sorted(present_vars)}."
        )

    id_cols = [
        c
        for c in (
            "date",
            "year",
            "month",
            "day",
            "latitude",
            "longitude",
            "model",
            "scenario",
        )
        if c in data.columns
    ]
    wide = data.pivot_table(
        index=id_cols, columns="variable", values="value", aggfunc="mean"
    ).reset_index()
    wide.columns.name = None

    temp_c = wide["tas"].to_numpy(dtype=float)
    if np.nanmedian(temp_c) > 150.0:
        raise ValueError(
            "tas values appear to be in Kelvin (> 150); call nexgddp_* with convert_units=True."
        )
    rh = np.clip(wide["hurs"].to_numpy(dtype=float), 1e-6, 100.0)
    dewpoint_c = dewpoint_from_relative_humidity(temp_c, rh)

    out = wide[id_cols].copy()
    out["temp_c"] = temp_c
    out["rh"] = rh
    out["dewpoint_c"] = dewpoint_c
    out["wet_bulb"] = wet_bulb_temperature(temp_c, rh)
    out["heat_index"] = heat_index(temp_c, rh)
    out["wbgt"] = wbgt_simple(temp_c, dewpoint_c)
    out["humidex"] = humidex(temp_c, dewpoint_c)

    if "sfcWind" in wide.columns:
        wind = wide["sfcWind"].to_numpy(dtype=float)
        out["wind_speed"] = wind
        tmrt_vals: Optional[np.ndarray] = None
        if solar_load and "rsds" in wide.columns:
            solar = wide["rsds"].to_numpy(dtype=float)
            out["solar_radiation"] = solar
            tmrt_vals = np.asarray(
                mean_radiant_temperature(temp_c, solar, wind), dtype=float
            )
        out["utci"] = utci(
            temp_c, wind_speed=wind, dewpoint_c=dewpoint_c, tmrt=tmrt_vals
        )
        out["utci_stress"] = utci_category(out["utci"].to_numpy(dtype=float))

    out["wbgt_risk"] = wbgt_risk_category(out["wbgt"].to_numpy(dtype=float))
    out["heat_index_risk"] = heat_index_risk_category(
        out["heat_index"].to_numpy(dtype=float)
    )
    return out.reset_index(drop=True)
