"""NASA NEX-GDDP-CMIP6 daily 0.25-degree projections from ``s3://nex-gddp-cmip6``.

Cell centres sit 0.125 degrees off the ERA5 and IMD grids: match by polygon or nearest cell.
Values are bias-corrected against GMFD: compute changes against NEX-GDDP historical.
"""

from __future__ import annotations

import calendar
import logging
import math
import os
import re
import tempfile
import threading
import time
import warnings
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import netCDF4
import numpy as np
import pandas as pd
import requests

from ._geo_utils import (
    NETCDF_LOCK,
    clean_months,
    filter_by_bbox,
    filter_by_geojson,
    nearest_cell,
    read_region,
    split_dates,
    validate_bbox,
    validate_point,
)
from .cache import load_cached_frame, save_cached_frame, source_cache_key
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
from .processing.grid_output import check_accumulation

logger = logging.getLogger(__name__)

_S3_BASE_URL = "https://nex-gddp-cmip6.s3.us-west-2.amazonaws.com"
_S3_PREFIX = "NEX-GDDP-CMIP6"
_NCCS_NCSS_BASE = "https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6"
_360_DAY_MODELS = frozenset(
    {"UKESM1-0-LL", "HadGEM3-GC31-LL", "HadGEM3-GC31-MM", "KACE-1-0-G"}
)
_S3_XML_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
_UA = "varunayan"


def _is_regional_bbox(
    north: float, south: float, east: float, west: float
) -> bool:
    """Return True when the requested bbox covers less than 25% of the globe."""
    lat_span = max(0.0, north - south)
    lon_span = (east - west) if east >= west else (360.0 - (west - east))
    return (lat_span * lon_span) < 0.25 * 180.0 * 360.0


def _month_end_day(year: int, month: int, model: str) -> int:
    """Return the last valid day of *month* for *model*'s calendar."""
    if model in _360_DAY_MODELS:
        return 30
    return calendar.monthrange(year, month)[1]

_VALID_FREQUENCIES: Tuple[str, ...] = ("daily", "monthly", "yearly")
_VALID_VERSIONS: Tuple[str, ...] = ("latest", "v2.0", "v1.2", "v1.1", "v1.0")
_VERSION_RANK: Dict[str, int] = {"v2.0": 4, "v1.2": 3, "v1.1": 2, "v1.0": 1}

_PARALLEL_FILES = 4
_RANGE_WORKERS = 8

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

# from S3 index_md5.txt to index_v2.0_md5.txt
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

# S3 listings: (model, scenario, variable) -> {year: {ver: key}}
_S3_LISTING_CACHE: Dict[Tuple[str, str, str], Dict[int, Dict[str, str]]] = {}

_FNAME_YEAR_VER_RE = re.compile(r"_(\d{4})(?:_(v\d+\.\d+))?\.nc$")


def list_nexgddp_variables() -> pd.DataFrame:
    """Return the NASA NEX-GDDP-CMIP6 daily surface variables."""
    return pd.DataFrame(
        _VARIABLES_SPEC,
        columns=["variable", "description", "raw_unit", "unit", "era5_equivalent"],
    )


def list_nexgddp_scenarios() -> pd.DataFrame:
    """Return the NASA NEX-GDDP-CMIP6 scenarios (historical and SSPs)."""
    return pd.DataFrame(
        _SCENARIOS_SPEC,
        columns=["scenario", "description", "start_year", "end_year", "cds_equivalent"],
    )


def list_nexgddp_models() -> pd.DataFrame:
    """Return the NASA NEX-GDDP-CMIP6 GCMs with ensemble and availability."""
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
    accumulation: str = "total",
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
    check_accumulation(accumulation)

    months_clean = clean_months(months)

    for s in scens_norm:
        lo, hi = _SCENARIO_BOUNDS[s]
        if sy < lo or ey > hi:
            raise ValueError(
                f"Years {sy}-{ey} outside valid range {lo}-{hi} for scenario '{s}'."
            )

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
        "accumulation": accumulation,
    }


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
        root = ET.fromstring(resp.content)  # nosec B314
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
    """Return (s3_key, resolved_version) for one annual NEX-GDDP file."""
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
    if units:
        try:
            return split_dates(tvar[:], units, getattr(tvar, "calendar", "standard"))
        except Exception:
            pass

    # infer the calendar from the day count
    cal = {360: "360_day", 366: "all_leap"}.get(n_t, "noleap")
    return split_dates(np.arange(n_t), f"days since {fallback_year}-01-01", cal)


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


_COLUMNS = [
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

_TEMP_VARS = frozenset(r[0] for r in _VARIABLES_SPEC if r[2:4] == ("K", "degC"))
_FLUX_VARS = frozenset(
    r[0] for r in _VARIABLES_SPEC if r[2:4] == ("kg m-2 s-1", "mm/day")
)


def _empty_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=_COLUMNS)


def _tidy_frame(
    data: np.ndarray,
    lats: np.ndarray,
    lons: np.ndarray,
    dates: Tuple[np.ndarray, np.ndarray, np.ndarray],
    iso: np.ndarray,
    model: str,
    scenario: str,
    variable: str,
    convert_units: bool,
) -> pd.DataFrame:
    """Long table of a (time, lat, lon) block, without missing cells."""
    # sentinel fill values such as 1e20
    data = np.where(np.abs(data) > 1e15, np.nan, data)
    data = _convert_values(data, variable, convert_units)

    n_t, n_lat, n_lon = data.shape
    flat = data.ravel()
    valid = ~np.isnan(flat)
    if not np.any(valid):
        return _empty_frame()

    t_grid = np.repeat(np.arange(n_t), n_lat * n_lon)[valid]
    lat_grid = np.tile(np.repeat(lats, n_lon), n_t)[valid]
    lon_grid = np.tile(lons, n_t * n_lat)[valid]
    years, months, days = dates
    return pd.DataFrame(
        {
            "date": iso[t_grid],
            "year": years[t_grid],
            "month": months[t_grid],
            "day": days[t_grid],
            "latitude": np.round(lat_grid, 4),
            "longitude": np.round(lon_grid, 4),
            "model": model,
            "scenario": scenario,
            "variable": variable,
            "value": flat[valid],
        }
    )


def _select_cells(
    lats: np.ndarray,
    lons: np.ndarray,
    north: float,
    south: float,
    east: float,
    west: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Latitude and longitude indices inside the box, and longitudes in -180..180."""
    lons = ((lons + 180.0) % 360.0) - 180.0
    lat_idx = np.where((lats >= south) & (lats <= north))[0]
    if west <= east:
        lon_idx = np.where((lons >= west) & (lons <= east))[0]
    else:
        lon_idx = np.where((lons >= west) | (lons <= east))[0]
    return lat_idx, lon_idx, lons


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
    lons = np.asarray(ds.variables["lon"][:], dtype=float)
    lat_idx, lon_idx, lons_norm = _select_cells(lats, lons, north, south, east, west)
    if len(lat_idx) == 0 or len(lon_idx) == 0:
        return _empty_frame()

    years_arr, months_arr, days_arr, iso_list = _decode_nc_dates(ds, year)
    t_idx = np.where(np.isin(months_arr, list(months)))[0]
    if len(t_idx) == 0:
        return _empty_frame()

    v = ds.variables[variable]
    lat_sl = slice(int(lat_idx[0]), int(lat_idx[-1]) + 1)
    # contiguous lon runs keep hyperslab reads fast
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

    dates = (years_arr[t_idx], months_arr[t_idx], days_arr[t_idx])
    iso = np.array([iso_list[i] for i in t_idx])
    return _tidy_frame(
        data, sel_lats, sel_lons, dates, iso, model, scenario, variable, convert_units
    )


def _try_fsspec_h5netcdf(
    s3_url: str,
    variable: str,
    model: str,
    scenario: str,
    months: Sequence[int],
    north: float,
    south: float,
    east: float,
    west: float,
    convert_units: bool,
) -> Optional[pd.DataFrame]:
    """Read the subset by HTTP byte ranges, if fsspec and h5netcdf are installed."""
    try:
        import fsspec  # type: ignore[import-not-found]
        import xarray as xr
    except ImportError:
        return None
    try:
        with fsspec.open(s3_url, mode="rb") as fobj:
            with xr.open_dataset(fobj, engine="h5netcdf", decode_times=False) as ds:
                lats = np.asarray(ds["lat"].values, dtype=float)
                lons = np.asarray(ds["lon"].values, dtype=float)
                lat_idx, lon_idx, lons_norm = _select_cells(
                    lats, lons, north, south, east, west
                )
                if len(lat_idx) == 0 or len(lon_idx) == 0:
                    return _empty_frame()
                time_attrs = ds["time"].attrs
                years, months_arr, days, iso = split_dates(
                    ds["time"].values,
                    time_attrs.get("units", ""),
                    time_attrs.get("calendar", "standard"),
                )
                t_idx = np.where(np.isin(months_arr, list(months)))[0]
                if len(t_idx) == 0:
                    return _empty_frame()
                sub: np.ndarray = np.asarray(
                    ds[variable].isel(time=t_idx, lat=lat_idx, lon=lon_idx).values,
                    dtype=np.float64,
                )
                return _tidy_frame(
                    sub,
                    lats[lat_idx],
                    lons_norm[lon_idx],
                    (years[t_idx], months_arr[t_idx], days[t_idx]),
                    np.array(iso)[t_idx],
                    model,
                    scenario,
                    variable,
                    convert_units,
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
    timeout: int = 60,
    ncss_down: Optional[threading.Event] = None,
) -> Optional[pd.DataFrame]:
    """Download the subset from the NASA NCCS subset server (NCSS)."""
    if ncss_down is not None and ncss_down.is_set():
        return None
    ncss_url = _nccs_ncss_url_from_key(s3_key)
    m_min, m_max = min(months), max(months)
    end_day = _month_end_day(year, m_max, model)
    # there are no cells south of 60S
    params: Dict[str, Any] = {
        "var": variable,
        "north": min(90.0, north + 0.25),
        "south": max(-60.0, south - 0.25),
        "west": max(-180.0, west - 0.25),
        "east": min(180.0, east + 0.25),
        "time_start": f"{year:04d}-{m_min:02d}-01T00:00:00Z",
        "time_end": f"{year:04d}-{m_max:02d}-{end_day:02d}T23:59:59Z",
        "accept": "netcdf4",
    }
    req_timeout = min(timeout, 60)

    retried_day = False
    for attempt in range(2):
        try:
            resp = requests.get(  # nosec B113
                ncss_url,
                params=params,
                headers={"User-Agent": _UA},
                timeout=req_timeout,
            )
            if (
                resp.status_code == 400
                and not retried_day
                and "dayOfMonth" in resp.text
            ):
                fallback_day = 28 if m_max == 2 else 30
                params["time_end"] = (
                    f"{year:04d}-{m_max:02d}-{fallback_day:02d}T23:59:59Z"
                )
                retried_day = True
                continue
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
                with NETCDF_LOCK, netCDF4.Dataset(tmp_path) as ds:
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
        except (
            requests.exceptions.SSLError,
            requests.exceptions.ChunkedEncodingError,
        ) as exc:
            if attempt == 0:
                logger.debug("NASA NCCS NCSS transient error (%s); retrying.", exc)
                continue
            logger.debug("NASA NCCS NCSS failed (%s); falling back to AWS S3.", exc)
            return None
        except Exception as exc:
            if attempt == 0 and isinstance(
                exc, (requests.ConnectionError, requests.Timeout)
            ):
                logger.debug("NASA NCCS NCSS connection retry (%s).", exc)
                continue
            # an unreachable server would cost the timeout on every file
            if ncss_down is not None and isinstance(
                exc, (requests.ConnectionError, requests.Timeout)
            ):
                ncss_down.set()
            logger.debug("NASA NCCS NCSS failed (%s); falling back to AWS S3.", exc)
            return None
    return None


def _download_file_parallel_ranges(
    url: str,
    dest_path: Path,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> None:
    """Download a file with parallel HTTP range requests."""
    head = requests.head(  # nosec B113
        url, headers={"User-Agent": _UA}, timeout=min(timeout, 30)
    )
    head.raise_for_status()
    total_size = int(head.headers.get("Content-Length", "0"))
    accepts_ranges = head.headers.get("Accept-Ranges", "").lower() == "bytes"

    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")

    if not accepts_ranges or total_size < 4 * 1024 * 1024:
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

    chunk_size = math.ceil(total_size / _RANGE_WORKERS)
    ranges = [
        (i * chunk_size, min((i + 1) * chunk_size - 1, total_size - 1))
        for i in range(_RANGE_WORKERS)
        if i * chunk_size < total_size
    ]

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
                expected = end - start + 1
                written = 0
                with open(tmp_path, "r+b") as fh:
                    fh.seek(start)
                    for part in r.iter_content(chunk_size=512 * 1024):
                        written += len(part)
                        # a longer reply would overwrite the next range
                        if written > expected:
                            break
                        fh.write(part)
                if written != expected:
                    raise IOError(
                        f"Wrong range length: got {written}, expected {expected}"
                    )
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
    ncss_down: Optional[threading.Event] = None,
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
    cache_key = source_cache_key(cache_params)
    cached = load_cached_frame(cache_key) if use_cache else None
    if cached is not None:
        logger.info(
            "Loading NEX-GDDP-CMIP6 %s (%s/%s/%d) from cache.",
            variable,
            model,
            scenario,
            year,
        )
        return cached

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

    df: Optional[pd.DataFrame] = None
    # Server-side NCSS cropping is ~24x faster than pulling global daily chunks over S3.
    if _is_regional_bbox(north, south, east, west):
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
            ncss_down=ncss_down,
        )

    # Serial fsspec range reads only pay off for very short windows (<= 2 months).
    if _incomplete(df, months) and len(months) <= 2:
        df = _try_fsspec_h5netcdf(
            s3_url,
            variable,
            model,
            scenario,
            months,
            north,
            south,
            east,
            west,
            convert_units,
        )

    if _incomplete(df, months):
        with tempfile.TemporaryDirectory(prefix="varunayan_nexgddp_") as tmp_dir:
            local_nc = Path(tmp_dir) / os.path.basename(s3_key)
            _download_file_parallel_ranges(
                s3_url,
                local_nc,
                timeout=timeout,
                retry_attempts=retry_attempts,
            )
            with NETCDF_LOCK, netCDF4.Dataset(str(local_nc)) as ds:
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

    if df is None:
        df = _empty_frame()
    if _incomplete(df, months):
        warnings.warn(
            f"NEX-GDDP-CMIP6 {variable} ({model}/{scenario}/{year}) has "
            f"{df['date'].nunique()} days; it is not cached."
        )
    elif use_cache:
        save_cached_frame(cache_key, df)

    return df


def _incomplete(df: Optional[pd.DataFrame], months: Sequence[int]) -> bool:
    """None, or fewer than 28 dates a month: a failed or truncated read."""
    return df is None or df["date"].nunique() < 28 * len(set(months))


def _group_cols(frequency: str) -> List[str]:
    period = ["year", "month"] if frequency == "monthly" else ["year"]
    return period + ["latitude", "longitude", "model", "scenario", "variable"]


def _aggregate_frequency(
    df: pd.DataFrame,
    frequency: str,
    accumulation: str = "total",
    convert_units: bool = True,
) -> pd.DataFrame:
    """Monthly or yearly means; precipitation (mm/day once converted) is summed
    to a period total when accumulation='total'. Unconverted precipitation
    is a rate (kg m-2 s-1), so it is always averaged."""
    if df.empty or frequency == "daily":
        return df
    group_cols = _group_cols(frequency)
    grouped = df.groupby(group_cols, as_index=False, sort=True)["value"]
    agg = pd.DataFrame(grouped.mean())
    if accumulation == "total" and convert_units:
        acc = agg["variable"].isin(_FLUX_VARS).to_numpy()
        if acc.any():
            totals = grouped.sum(min_count=1)
            agg.loc[acc, "value"] = totals.loc[acc, "value"].to_numpy()
    return agg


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
    combos = [
        (mdl, scen, var, yr)
        for mdl in parsed["models"]
        for scen in parsed["scenarios"]
        for var in parsed["variables"]
        for yr in parsed["years"]
    ]

    def fetch(combo: Tuple[str, str, str, int]) -> pd.DataFrame:
        mdl, scen, var, yr = combo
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
            ncss_down=ncss_down,
        )
        # a file holds one year, so no period spans two files
        return _aggregate_frequency(
            df, parsed["frequency"], parsed["accumulation"], convert_units
        )

    ncss_down = threading.Event()
    with ThreadPoolExecutor(max_workers=_PARALLEL_FILES) as pool:
        frames = [df for df in pool.map(fetch, combos) if not df.empty]
    if not frames:
        return _empty_frame()
    out = pd.concat(frames, ignore_index=True)
    if parsed["frequency"] == "daily":
        return out
    return out.sort_values(_group_cols(parsed["frequency"]), ignore_index=True)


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
    accumulation: str = "total",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections for a bounding box.

    With ``frequency`` 'monthly' or 'yearly', precipitation (``pr``) is the
    total over each period (``accumulation='total'``, mm) or the mean daily
    amount (``accumulation='daily_mean'``, mm/day); other variables are means.
    """
    parsed = _validate_inputs(
        variables,
        scenario,
        model,
        start_year,
        end_year,
        months,
        frequency,
        version,
        accumulation,
    )
    n, s, e, w = validate_bbox(north, south, east, west)
    df = _fetch_nexgddp(
        parsed, n, s, e, w, convert_units, use_cache, timeout, retry_attempts
    )
    if df.empty:
        return df
    return filter_by_bbox(df, n, s, e, w)


def nexgddp_geojson(
    variables: Union[str, Sequence[str]],
    scenario: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: int,
    end_year: int,
    geojson_file: Union[str, os.PathLike[str]],
    months: Optional[Sequence[int]] = None,
    frequency: str = "daily",
    accumulation: str = "total",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections for a GeoJSON polygon.

    ``accumulation`` is as in :func:`nexgddp_bbox`.
    """
    parsed = _validate_inputs(
        variables,
        scenario,
        model,
        start_year,
        end_year,
        months,
        frequency,
        version,
        accumulation,
    )
    region = read_region(geojson_file)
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
    accumulation: str = "total",
    version: str = "latest",
    convert_units: bool = True,
    use_cache: bool = True,
    timeout: int = 300,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download NASA NEX-GDDP-CMIP6 0.25-degree projections at the nearest grid cell.

    ``accumulation`` is as in :func:`nexgddp_bbox`.
    """
    parsed = _validate_inputs(
        variables,
        scenario,
        model,
        start_year,
        end_year,
        months,
        frequency,
        version,
        accumulation,
    )
    lat, lon = validate_point(latitude, longitude)

    n = min(90.0, lat + 0.5)
    s = max(-90.0, lat - 0.5)
    e = min(180.0, lon + 0.5)
    w = max(-180.0, lon - 0.5)

    df = _fetch_nexgddp(
        parsed, n, s, e, w, convert_units, use_cache, timeout, retry_attempts
    )
    if df.empty:
        return df

    return nearest_cell(df, lat, lon).reset_index(drop=True)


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
        Pairs daily-mean ``tas`` with daily-mean ``hurs``; ``tasmax`` with
        daily-mean ``hurs`` overstates the afternoon wet-bulb temperature. The
        v1.0 files have humidity artifacts.
    """
    if data is None:
        if scenario is None or model is None or start_year is None or end_year is None:
            raise ValueError(
                "Provide either `data` or (`scenario`, `model`, `start_year`, `end_year`)."
            )
        req_vars = ["tas", "hurs", "sfcWind"] + (["rsds"] if solar_load else [])
        common: Dict[str, Any] = {
            "variables": req_vars,
            "scenario": scenario,
            "model": model,
            "start_year": start_year,
            "end_year": end_year,
            "months": months,
            "version": version,
            "use_cache": use_cache,
            "timeout": timeout,
            "retry_attempts": retry_attempts,
        }
        if geojson_file is not None:
            data = nexgddp_geojson(geojson_file=geojson_file, **common)
        elif latitude is not None and longitude is not None:
            data = nexgddp_point(latitude=latitude, longitude=longitude, **common)
        elif (
            north is not None
            and south is not None
            and east is not None
            and west is not None
        ):
            data = nexgddp_bbox(
                north=north, south=south, east=east, west=west, **common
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
