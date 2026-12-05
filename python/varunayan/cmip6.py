"""CMIP6 climate projections from the Copernicus Climate Data Store.

Downloads and processes Coupled Model Intercomparison Project Phase 6 (CMIP6)
climate projections from Copernicus CDS (``projections-cmip6``) across 58
models, 51 variables, 9 experiments (historical and SSPs), and monthly, daily,
or fixed temporal resolutions (Eyring et al. 2016).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cdsapi
import geopandas as gpd
import netCDF4
import numpy as np
import pandas as pd

from ._geo_utils import filter_by_geojson, haversine_km
from .cache import get_cache_dir
from .config import ensure_cdsapi_config

logger = logging.getLogger(__name__)

_CMIP6_DATASET = "projections-cmip6"
_YEAR_MIN = 1850
_YEAR_MAX = 2300

_TEMPORAL_RESOLUTIONS: Tuple[str, ...] = ("monthly", "daily", "fixed")

_PRESSURE_LEVELS: Tuple[str, ...] = (
    "1",
    "5",
    "10",
    "20",
    "30",
    "50",
    "70",
    "100",
    "150",
    "200",
    "250",
    "300",
    "400",
    "500",
    "600",
    "700",
    "850",
    "925",
    "1000",
)

_TEMP_VARS = frozenset(
    {
        "air_temperature",
        "daily_maximum_near_surface_air_temperature",
        "daily_minimum_near_surface_air_temperature",
        "near_surface_air_temperature",
        "sea_surface_temperature",
        "surface_temperature",
        "surface_temperature_of_sea_ice",
    }
)

_FLUX_VARS = frozenset(
    {
        "evaporation_including_sublimation_and_transpiration",
        "precipitation",
        "snowfall_flux",
        "total_runoff",
    }
)

_VARIABLE_RECORDS: List[Tuple[str, str, str, str, str, bool, str, Optional[str]]] = [
    (
        "air_temperature",
        "ta",
        "Air temperature",
        "K",
        "°C",
        True,
        "monthly, daily",
        "temperature",
    ),
    (
        "capacity_of_soil_to_store_water",
        "mrsofc",
        "Capacity of soil to store water",
        "kg m-2",
        "kg m-2",
        False,
        "fixed",
        None,
    ),
    (
        "daily_maximum_near_surface_air_temperature",
        "tasmax",
        "Daily maximum near-surface air temperature",
        "K",
        "°C",
        False,
        "monthly, daily",
        "maximum_2m_temperature_since_previous_post_processing",
    ),
    (
        "daily_minimum_near_surface_air_temperature",
        "tasmin",
        "Daily minimum near-surface air temperature",
        "K",
        "°C",
        False,
        "monthly, daily",
        "minimum_2m_temperature_since_previous_post_processing",
    ),
    (
        "eastward_near_surface_wind",
        "uas",
        "Eastward near-surface wind",
        "m s-1",
        "m s-1",
        False,
        "monthly, daily",
        "10m_u_component_of_wind",
    ),
    (
        "eastward_wind",
        "ua",
        "Eastward wind",
        "m s-1",
        "m s-1",
        True,
        "monthly, daily",
        "u_component_of_wind",
    ),
    (
        "evaporation_including_sublimation_and_transpiration",
        "evspsbl",
        "Evaporation including sublimation and transpiration",
        "kg m-2 s-1",
        "mm/day",
        False,
        "monthly",
        "evaporation",
    ),
    (
        "geopotential_height",
        "zg",
        "Geopotential height",
        "m",
        "m",
        True,
        "monthly, daily",
        "geopotential",
    ),
    (
        "grid_cell_area_for_atmospheric_grid_variables",
        "areacella",
        "Grid-cell area for atmospheric grid variables",
        "m2",
        "m2",
        False,
        "fixed",
        None,
    ),
    (
        "grid_cell_area_for_ocean_variables",
        "areacello",
        "Grid-cell area for ocean variables",
        "m2",
        "m2",
        False,
        "fixed",
        None,
    ),
    (
        "land_ice_area_percentage",
        "sftgif",
        "Land ice area percentage",
        "%",
        "%",
        False,
        "fixed",
        None,
    ),
    (
        "moisture_in_upper_portion_of_soil_column",
        "mrsos",
        "Moisture in upper portion of soil column",
        "kg m-2",
        "kg m-2",
        False,
        "monthly, daily",
        "volumetric_soil_water_layer_1",
    ),
    (
        "near_surface_air_temperature",
        "tas",
        "Near-surface air temperature",
        "K",
        "°C",
        False,
        "monthly, daily",
        "2m_temperature",
    ),
    (
        "near_surface_relative_humidity",
        "hurs",
        "Near-surface relative humidity",
        "%",
        "%",
        False,
        "monthly, daily",
        None,
    ),
    (
        "near_surface_specific_humidity",
        "huss",
        "Near-surface specific humidity",
        "1",
        "1",
        False,
        "monthly, daily",
        None,
    ),
    (
        "near_surface_wind_speed",
        "sfcWind",
        "Near-surface wind speed",
        "m s-1",
        "m s-1",
        False,
        "monthly, daily",
        None,
    ),
    (
        "northward_near_surface_wind",
        "vas",
        "Northward near-surface wind",
        "m s-1",
        "m s-1",
        False,
        "monthly, daily",
        "10m_v_component_of_wind",
    ),
    (
        "northward_wind",
        "va",
        "Northward wind",
        "m s-1",
        "m s-1",
        True,
        "monthly, daily",
        "v_component_of_wind",
    ),
    (
        "percentage_of_the_grid_cell_occupied_by_land_including_lakes",
        "sftlf",
        "Percentage of the grid cell occupied by land including lakes",
        "%",
        "%",
        False,
        "fixed",
        None,
    ),
    (
        "precipitation",
        "pr",
        "Precipitation",
        "kg m-2 s-1",
        "mm/day",
        False,
        "monthly, daily",
        "total_precipitation",
    ),
    (
        "relative_humidity",
        "hur",
        "Relative humidity",
        "%",
        "%",
        True,
        "monthly, daily",
        "relative_humidity",
    ),
    (
        "sea_area_percentage",
        "sftof",
        "Sea area percentage",
        "%",
        "%",
        False,
        "fixed",
        None,
    ),
    (
        "sea_floor_depth_below_geoid",
        "deptho",
        "Sea floor depth below geoid",
        "m",
        "m",
        False,
        "fixed",
        None,
    ),
    (
        "sea_ice_area_percentage_on_ocean_grid",
        "siconc",
        "Sea-ice area percentage on ocean grid",
        "%",
        "%",
        False,
        "monthly, daily",
        None,
    ),
    (
        "sea_ice_mass_per_area",
        "simass",
        "Sea-ice mass per area",
        "kg m-2",
        "kg m-2",
        False,
        "monthly",
        None,
    ),
    (
        "sea_ice_thickness",
        "sithick",
        "Sea ice thickness",
        "m",
        "m",
        False,
        "monthly",
        None,
    ),
    (
        "sea_level_pressure",
        "psl",
        "Sea level pressure",
        "Pa",
        "Pa",
        False,
        "monthly, daily",
        "mean_sea_level_pressure",
    ),
    (
        "sea_surface_height_above_geoid",
        "zos",
        "Sea surface height above geoid",
        "m",
        "m",
        False,
        "monthly",
        None,
    ),
    (
        "sea_surface_salinity",
        "sos",
        "Sea surface salinity",
        "0.001",
        "0.001",
        False,
        "monthly",
        None,
    ),
    (
        "sea_surface_temperature",
        "tos",
        "Sea surface temperature",
        "K",
        "°C",
        False,
        "monthly, daily",
        "sea_surface_temperature",
    ),
    (
        "snow_depth",
        "snd",
        "Snow depth",
        "m",
        "m",
        False,
        "monthly",
        "snow_depth",
    ),
    (
        "snowfall_flux",
        "prsn",
        "Snowfall flux",
        "kg m-2 s-1",
        "mm/day",
        False,
        "monthly, daily",
        "snowfall",
    ),
    (
        "specific_humidity",
        "hus",
        "Specific humidity",
        "1",
        "1",
        True,
        "monthly, daily",
        "specific_humidity",
    ),
    (
        "surface_air_pressure",
        "ps",
        "Surface air pressure",
        "Pa",
        "Pa",
        False,
        "monthly",
        "surface_pressure",
    ),
    (
        "surface_altitude",
        "orog",
        "Surface altitude",
        "m",
        "m",
        False,
        "fixed",
        None,
    ),
    (
        "surface_downward_eastward_wind_stress",
        "tauu",
        "Surface downward eastward wind stress",
        "Pa",
        "Pa",
        False,
        "monthly",
        None,
    ),
    (
        "surface_downward_northward_wind_stress",
        "tauv",
        "Surface downward northward wind stress",
        "Pa",
        "Pa",
        False,
        "monthly",
        None,
    ),
    (
        "surface_downwelling_longwave_radiation",
        "rlds",
        "Surface downwelling longwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        "surface_thermal_radiation_downwards",
    ),
    (
        "surface_downwelling_shortwave_radiation",
        "rsds",
        "Surface downwelling shortwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        "surface_solar_radiation_downwards",
    ),
    (
        "surface_snow_amount",
        "snw",
        "Surface snow amount",
        "kg m-2",
        "kg m-2",
        False,
        "monthly, daily",
        None,
    ),
    (
        "surface_temperature",
        "ts",
        "Surface temperature",
        "K",
        "°C",
        False,
        "monthly",
        "skin_temperature",
    ),
    (
        "surface_temperature_of_sea_ice",
        "tsice",
        "Surface temperature of sea ice",
        "K",
        "°C",
        False,
        "monthly",
        None,
    ),
    (
        "surface_upward_latent_heat_flux",
        "hfls",
        "Surface upward latent heat flux",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        "surface_latent_heat_flux",
    ),
    (
        "surface_upward_sensible_heat_flux",
        "hfss",
        "Surface upward sensible heat flux",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        "surface_sensible_heat_flux",
    ),
    (
        "surface_upwelling_longwave_radiation",
        "rlus",
        "Surface upwelling longwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        None,
    ),
    (
        "surface_upwelling_shortwave_radiation",
        "rsus",
        "Surface upwelling shortwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        None,
    ),
    (
        "toa_incident_shortwave_radiation",
        "rsdt",
        "TOA incident shortwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly",
        None,
    ),
    (
        "toa_outgoing_longwave_radiation",
        "rlut",
        "TOA outgoing longwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly, daily",
        None,
    ),
    (
        "toa_outgoing_shortwave_radiation",
        "rsut",
        "TOA outgoing shortwave radiation",
        "W m-2",
        "W m-2",
        False,
        "monthly",
        None,
    ),
    (
        "total_cloud_cover_percentage",
        "clt",
        "Total cloud cover percentage",
        "%",
        "%",
        False,
        "monthly, daily",
        "total_cloud_cover",
    ),
    (
        "total_runoff",
        "mrro",
        "Total runoff",
        "kg m-2 s-1",
        "mm/day",
        False,
        "monthly, daily",
        "runoff",
    ),
]

_MODEL_RECORDS: List[Tuple[str, str, str]] = [
    ("access_cm2", "ACCESS-CM2 (Australia)", "Australia"),
    ("access_esm1_5", "ACCESS-ESM1-5 (Australia)", "Australia"),
    ("awi_cm_1_1_mr", "AWI-CM-1-1-MR (Germany)", "Germany"),
    ("awi_esm_1_1_lr", "AWI-ESM-1-1-LR (Germany)", "Germany"),
    ("bcc_csm2_mr", "BCC-CSM2-MR (China)", "China"),
    ("bcc_esm1", "BCC-ESM1 (China)", "China"),
    ("cams_csm1_0", "CAMS-CSM1-0 (China)", "China"),
    ("canesm5", "CanESM5 (Canada)", "Canada"),
    ("canesm5_canoe", "CanESM5-CanOE (Canada)", "Canada"),
    ("cesm2", "CESM2 (USA)", "USA"),
    ("cesm2_fv2", "CESM2-FV2 (USA)", "USA"),
    ("cesm2_waccm", "CESM2-WACCM (USA)", "USA"),
    ("cesm2_waccm_fv2", "CESM2-WACCM-FV2 (USA)", "USA"),
    ("ciesm", "CIESM (China)", "China"),
    ("cmcc_cm2_hr4", "CMCC-CM2-HR4 (Italy)", "Italy"),
    ("cmcc_cm2_sr5", "CMCC-CM2-SR5 (Italy)", "Italy"),
    ("cmcc_esm2", "CMCC-ESM2 (Italy)", "Italy"),
    ("cnrm_cm6_1", "CNRM-CM6-1 (France)", "France"),
    ("cnrm_cm6_1_hr", "CNRM-CM6-1-HR (France)", "France"),
    ("cnrm_esm2_1", "CNRM-ESM2-1 (France)", "France"),
    ("e3sm_1_0", "E3SM-1-0 (USA)", "USA"),
    ("e3sm_1_1", "E3SM-1-1 (USA)", "USA"),
    ("e3sm_1_1_eca", "E3SM-1-1-ECA (USA)", "USA"),
    ("ec_earth3", "EC-Earth3 (Europe)", "Europe"),
    ("ec_earth3_aerchem", "EC-Earth3-AerChem (Europe)", "Europe"),
    ("ec_earth3_cc", "EC-Earth3-CC (Europe)", "Europe"),
    ("ec_earth3_veg", "EC-Earth3-Veg (Europe)", "Europe"),
    ("ec_earth3_veg_lr", "EC-Earth3-Veg-LR (Europe)", "Europe"),
    ("fgoals_f3_l", "FGOALS-f3-L (China)", "China"),
    ("fgoals_g3", "FGOALS-g3 (China)", "China"),
    ("fio_esm_2_0", "FIO-ESM-2-0 (China)", "China"),
    ("gfdl_esm4", "GFDL-ESM4 (USA)", "USA"),
    ("giss_e2_1_g", "GISS-E2-1-G (USA)", "USA"),
    ("giss_e2_1_h", "GISS-E2-1-H (USA)", "USA"),
    ("hadgem3_gc31_ll", "HadGEM3-GC31-LL (UK)", "UK"),
    ("hadgem3_gc31_mm", "HadGEM3-GC31-MM (UK)", "UK"),
    ("iitm_esm", "IITM-ESM (India)", "India"),
    ("inm_cm4_8", "INM-CM4-8 (Russia)", "Russia"),
    ("inm_cm5_0", "INM-CM5-0 (Russia)", "Russia"),
    ("ipsl_cm5a2_inca", "IPSL-CM5A2-INCA (France)", "France"),
    ("ipsl_cm6a_lr", "IPSL-CM6A-LR (France)", "France"),
    ("kace_1_0_g", "KACE-1-0-G (South Korea)", "South Korea"),
    ("kiost_esm", "KIOST-ESM (South Korea)", "South Korea"),
    ("mcm_ua_1_0", "MCM-UA-1-0 (USA)", "USA"),
    ("miroc6", "MIROC6 (Japan)", "Japan"),
    ("miroc_es2h", "MIROC-ES2H (Japan)", "Japan"),
    ("miroc_es2l", "MIROC-ES2L (Japan)", "Japan"),
    ("mpi_esm_1_2_ham", "MPI-ESM-1-2-HAM (Switzerland)", "Switzerland"),
    ("mpi_esm1_2_hr", "MPI-ESM1-2-HR (Germany)", "Germany"),
    ("mpi_esm1_2_lr", "MPI-ESM1-2-LR (Germany)", "Germany"),
    ("mri_esm2_0", "MRI-ESM2-0 (Japan)", "Japan"),
    ("nesm3", "NESM3 (China)", "China"),
    ("norcpm1", "NorCPM1 (Norway)", "Norway"),
    ("noresm2_lm", "NorESM2-LM (Norway)", "Norway"),
    ("noresm2_mm", "NorESM2-MM (Norway)", "Norway"),
    ("sam0_unicon", "SAM0-UNICON (South Korea)", "South Korea"),
    ("taiesm1", "TaiESM1", "Taiwan"),
    ("ukesm1_0_ll", "UKESM1-0-LL", "UK"),
]

_EXPERIMENT_RECORDS: List[Tuple[str, str, int, int, str]] = [
    (
        "historical",
        "Historical",
        1850,
        2014,
        "Historical climate simulation forced by observed greenhouse gases and aerosols",
    ),
    (
        "ssp1_1_9",
        "SSP1-1.9",
        2015,
        2100,
        "Very low greenhouse gas emissions (~1.5°C stabilization, sustainability)",
    ),
    (
        "ssp1_2_6",
        "SSP1-2.6",
        2015,
        2100,
        "Low greenhouse gas emissions (~2.0°C stabilization, sustainability)",
    ),
    (
        "ssp4_3_4",
        "SSP4-3.4",
        2015,
        2100,
        "Low-to-moderate radiative forcing (3.4 W m-2, inequality pathway)",
    ),
    (
        "ssp5_3_4os",
        "SSP5-3.4OS",
        2015,
        2100,
        "Overshoot pathway peaking near SSP5-8.5 before net-negative decline to 3.4 W m-2",
    ),
    (
        "ssp2_4_5",
        "SSP2-4.5",
        2015,
        2100,
        "Intermediate greenhouse gas emissions (middle-of-the-road, 4.5 W m-2)",
    ),
    (
        "ssp4_6_0",
        "SSP4-6.0",
        2015,
        2100,
        "Intermediate-to-high forcing (6.0 W m-2, inequality pathway)",
    ),
    (
        "ssp3_7_0",
        "SSP3-7.0",
        2015,
        2100,
        "High greenhouse gas emissions (regional rivalry, 7.0 W m-2)",
    ),
    (
        "ssp5_8_5",
        "SSP5-8.5",
        2015,
        2100,
        "Very high greenhouse gas emissions (fossil-fueled development, 8.5 W m-2)",
    ),
]

_VAR_META: Dict[str, Tuple[str, str, str, str, bool, str, Optional[str]]] = {
    rec[0]: rec[1:] for rec in _VARIABLE_RECORDS
}
_VALID_MODELS = frozenset(rec[0] for rec in _MODEL_RECORDS)
_VALID_EXPERIMENTS = frozenset(rec[0] for rec in _EXPERIMENT_RECORDS)


def list_cmip6_variables() -> pd.DataFrame:
    """Return a DataFrame of all 51 Copernicus CDS CMIP6 variables."""
    return pd.DataFrame(
        _VARIABLE_RECORDS,
        columns=[
            "variable",
            "cmip6_name",
            "description",
            "raw_unit",
            "unit",
            "requires_level",
            "temporal_resolution",
            "era5_equivalent",
        ],
    )


def list_cmip6_models() -> pd.DataFrame:
    """Return a DataFrame of all 58 Copernicus CDS CMIP6 models."""
    return pd.DataFrame(_MODEL_RECORDS, columns=["model", "label", "country"])


def list_cmip6_experiments() -> pd.DataFrame:
    """Return a DataFrame of all 9 Copernicus CDS CMIP6 experiments."""
    return pd.DataFrame(
        _EXPERIMENT_RECORDS,
        columns=["experiment", "label", "start_year", "end_year", "description"],
    )


def _as_unique_str_list(value: Union[str, Sequence[str]], name: str) -> List[str]:
    if isinstance(value, str):
        items = [value]
    else:
        items = [str(v) for v in value]
    seen: Dict[str, None] = {}
    for item in items:
        seen[item] = None
    out = list(seen.keys())
    if not out:
        raise ValueError(f"{name} must be a non-empty string or sequence of strings.")
    return out


def _validate_inputs(
    variables: Union[str, Sequence[str]],
    experiment: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: Optional[int],
    end_year: Optional[int],
    temporal_resolution: str,
    months: Optional[Sequence[int]],
    levels: Optional[Union[str, int, Sequence[Union[str, int]]]],
) -> Dict[str, Any]:
    if temporal_resolution not in _TEMPORAL_RESOLUTIONS:
        raise ValueError(
            f"Invalid temporal_resolution '{temporal_resolution}'. "
            f"Must be one of: {', '.join(_TEMPORAL_RESOLUTIONS)}."
        )

    var_list = _as_unique_str_list(variables, "variables")
    bad_vars = [v for v in var_list if v not in _VAR_META]
    if bad_vars:
        raise ValueError(
            f"Invalid CMIP6 variable(s): {', '.join(bad_vars)}. "
            "See list_cmip6_variables()."
        )

    exp_list = _as_unique_str_list(experiment, "experiment")
    bad_exps = [e for e in exp_list if e not in _VALID_EXPERIMENTS]
    if bad_exps:
        raise ValueError(
            f"Invalid CMIP6 experiment(s): {', '.join(bad_exps)}. "
            "See list_cmip6_experiments()."
        )

    model_list = _as_unique_str_list(model, "model")
    bad_models = [m for m in model_list if m not in _VALID_MODELS]
    if bad_models:
        raise ValueError(
            f"Invalid CMIP6 model(s): {', '.join(bad_models)}. "
            "See list_cmip6_models()."
        )

    for v in var_list:
        allowed = [s.strip() for s in _VAR_META[v][5].split(",")]
        if temporal_resolution not in allowed:
            raise ValueError(
                f"Variable '{v}' does not support temporal_resolution="
                f"'{temporal_resolution}' (supported: {', '.join(allowed)})."
            )

    years: Optional[List[int]]
    months_norm: Optional[List[int]]
    if temporal_resolution == "fixed":
        years = None
        months_norm = None
    else:
        if start_year is None or end_year is None:
            raise ValueError(
                "start_year and end_year are required when temporal_resolution "
                "is 'monthly' or 'daily'."
            )
        sy, ey = int(start_year), int(end_year)
        if sy > ey:
            raise ValueError("start_year must be <= end_year.")
        if sy < _YEAR_MIN or ey > _YEAR_MAX:
            raise ValueError(
                f"Years must lie within {_YEAR_MIN}-{_YEAR_MAX}; requested {sy}-{ey}."
            )
        years = list(range(sy, ey + 1))
        raw_months = list(range(1, 13)) if months is None else [int(m) for m in months]
        months_norm = sorted(set(raw_months))
        if not months_norm or any(m < 1 or m > 12 for m in months_norm):
            raise ValueError("months must contain integers between 1 and 12.")

    levels_norm: Optional[List[str]] = None
    if levels is not None:
        if isinstance(levels, (str, int)):
            levels_norm = [str(levels)]
        else:
            levels_norm = [str(lv) for lv in levels]
        bad_lvls = [lv for lv in levels_norm if lv not in _PRESSURE_LEVELS]
        if bad_lvls:
            raise ValueError(
                f"Invalid CMIP6 pressure level(s): {', '.join(bad_lvls)}. "
                f"Valid levels (hPa): {', '.join(_PRESSURE_LEVELS)}."
            )

    requires_level = {v: _VAR_META[v][4] for v in var_list}
    need_lvl_vars = [v for v, req in requires_level.items() if req]
    if need_lvl_vars and not levels_norm:
        raise ValueError(
            f"Pressure-level variable(s) ({', '.join(need_lvl_vars)}) require "
            "the `levels` argument (e.g. levels=['850', '500'])."
        )

    return {
        "variables": var_list,
        "experiment": exp_list,
        "model": model_list,
        "years": years,
        "months": months_norm,
        "levels": levels_norm,
        "requires_level": requires_level,
    }


def _build_cmip6_request(
    variable: str,
    experiment: str,
    model: str,
    temporal_resolution: str = "monthly",
    years: Optional[Sequence[int]] = None,
    months: Optional[Sequence[int]] = None,
    levels: Optional[Sequence[str]] = None,
    area: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Build a single Copernicus CDS ``projections-cmip6`` request payload."""
    req: Dict[str, Any] = {
        "temporal_resolution": temporal_resolution,
        "experiment": experiment,
        "variable": variable,
        "model": model,
    }
    if temporal_resolution != "fixed":
        if years is not None:
            req["year"] = [str(y) for y in years]
        if months is not None:
            req["month"] = [f"{int(m):02d}" for m in months]
    if _VAR_META[variable][4] and levels is not None:
        req["level"] = [str(lv) for lv in levels]
    if area is not None:
        req["area"] = [float(a) for a in area]
    return req


def _parse_cf_time(
    time_vals: np.ndarray, time_units: str, calendar: str = "standard"
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[str]]:
    """Decode CF time coordinates across standard, 365_day/noleap, 366_day, and 360_day calendars."""
    cal = (calendar or "standard").strip().lower()
    m = re.match(
        r"^\s*(seconds?|minutes?|hours?|days?|months?)\s+since\s+"
        r"(\d{4})-(\d{1,2})-(\d{1,2})"
        r"(?:[T\s]+(\d{1,2}):(\d{1,2})(?::(\d{1,2}(?:\.\d+)?))?)?",
        time_units.strip(),
        flags=re.IGNORECASE,
    )
    if m is None:
        raise ValueError(
            f"Unsupported CF time units in CMIP6 NetCDF file: {time_units}"
        )

    unit_kind = m.group(1).lower().rstrip("s")
    y0, m0, d0 = int(m.group(2)), int(m.group(3)), int(m.group(4))
    h0 = float(m.group(5)) if m.group(5) is not None else 0.0
    min0 = float(m.group(6)) if m.group(6) is not None else 0.0
    s0 = float(m.group(7)) if m.group(7) is not None else 0.0

    tv = np.asarray(time_vals, dtype=float)
    yr: np.ndarray
    mo: np.ndarray
    dy: np.ndarray

    if unit_kind == "month":
        total_m = y0 * 12 + (m0 - 1) + np.round(tv).astype(int)
        yr = (total_m // 12).astype(int)
        mo = (total_m % 12 + 1).astype(int)
        dy = np.full(len(yr), d0, dtype=int)
        dates = [
            f"{int(y):04d}-{int(mm):02d}-{int(dd):02d}" for y, mm, dd in zip(yr, mo, dy)
        ]
        return yr, mo, dy, dates

    scale = {
        "day": 1.0,
        "hour": 1.0 / 24.0,
        "minute": 1.0 / 1440.0,
        "second": 1.0 / 86400.0,
    }[unit_kind]
    base_frac = (h0 * 3600.0 + min0 * 60.0 + s0) / 86400.0
    day_offsets = np.floor(tv * scale + base_frac + 1e-9).astype(int)

    if cal == "360_day":
        base_ord = y0 * 360 + (m0 - 1) * 30 + (d0 - 1)
        ord_vals = base_ord + day_offsets
        yr = (ord_vals // 360).astype(int)
        rem = ord_vals - yr * 360
        mo = (rem // 30 + 1).astype(int)
        dy = (rem - (mo - 1) * 30 + 1).astype(int)
    elif cal in ("365_day", "noleap", "366_day", "all_leap"):
        dpm = (
            [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
            if cal in ("365_day", "noleap")
            else [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        )
        yr_len = sum(dpm)
        cum = np.array([0] + list(np.cumsum(dpm)), dtype=int)
        base_ord = y0 * yr_len + int(cum[m0 - 1]) + (d0 - 1)
        ord_vals = base_ord + day_offsets
        yr = (ord_vals // yr_len).astype(int)
        doy = ord_vals - yr * yr_len
        mo = np.asarray(np.searchsorted(cum[1:], doy, side="right"), dtype=int) + 1
        dy = (doy - cum[mo - 1] + 1).astype(int)
    else:
        base_dt = date(y0, m0, d0)
        py_dates = [base_dt + timedelta(days=int(off)) for off in day_offsets]
        yr = np.array([d.year for d in py_dates], dtype=int)
        mo = np.array([d.month for d in py_dates], dtype=int)
        dy = np.array([d.day for d in py_dates], dtype=int)

    dates = [
        f"{int(y):04d}-{int(mm):02d}-{int(dd):02d}" for y, mm, dd in zip(yr, mo, dy)
    ]
    return yr, mo, dy, dates


def _extract_nc_files(downloaded_file: str, extract_dir: str) -> List[str]:
    if not os.path.isfile(downloaded_file):
        raise FileNotFoundError(f"Downloaded CMIP6 file not found: {downloaded_file}")

    if zipfile.is_zipfile(downloaded_file):
        sub_dir = tempfile.mkdtemp(prefix="cmip6_unzip_", dir=extract_dir)
        with zipfile.ZipFile(downloaded_file, "r") as zf:
            zf.extractall(sub_dir)
        nc_files = sorted(
            os.path.join(root, fname)
            for root, _, fnames in os.walk(sub_dir)
            for fname in fnames
            if fname.endswith((".nc", ".nc4"))
        )
        if not nc_files:
            raise RuntimeError(
                "No NetCDF (.nc) files found inside the downloaded CMIP6 archive."
            )
        return nc_files
    return [downloaded_file]


def _read_cmip6_nc(
    nc_files: Sequence[str],
    variable: str,
    model: str,
    experiment: str,
    temporal_resolution: str = "monthly",
    convert_units: bool = True,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    months: Optional[Sequence[int]] = None,
) -> pd.DataFrame:
    short_name = _VAR_META[variable][0]
    ignore_re = re.compile(
        r"(_bnds|_bounds|^lat|^lon|^time|^plev|^lev|^height|^vertices|^type)",
        re.IGNORECASE,
    )

    frames: List[pd.DataFrame] = []
    for nc_path in nc_files:
        ds = netCDF4.Dataset(nc_path, "r")
        try:
            all_vars = list(ds.variables.keys())
            if short_name in all_vars:
                data_var_name = short_name
            elif variable in all_vars:
                data_var_name = variable
            else:
                candidates = [v for v in all_vars if not ignore_re.search(v)]
                if not candidates:
                    raise KeyError(
                        f"Could not identify data variable in CMIP6 NetCDF file. "
                        f"Available: {all_vars}"
                    )
                data_var_name = candidates[0]

            var = ds.variables[data_var_name]
            dim_names = list(var.dimensions)

            lat_dim = next(
                (d for d in ("lat", "latitude", "y", "j") if d in dim_names), None
            )
            lon_dim = next(
                (d for d in ("lon", "longitude", "x", "i") if d in dim_names), None
            )
            time_dim = next((d for d in ("time", "valid_time") if d in dim_names), None)
            lev_dim = next(
                (
                    d
                    for d in ("plev", "level", "lev", "pressure_level")
                    if d in dim_names
                ),
                None,
            )

            if lat_dim is None or lon_dim is None:
                raise ValueError(
                    "CMIP6 NetCDF file does not have recognizable latitude/longitude dimensions."
                )

            lat_coord = (
                "lat"
                if "lat" in ds.variables
                else "latitude" if "latitude" in ds.variables else lat_dim
            )
            lon_coord = (
                "lon"
                if "lon" in ds.variables
                else "longitude" if "longitude" in ds.variables else lon_dim
            )

            lat_raw = np.asarray(ds.variables[lat_coord][:], dtype=float)
            lon_raw = np.asarray(ds.variables[lon_coord][:], dtype=float)
            if lat_raw.ndim == 2 or lon_raw.ndim == 2:
                raise ValueError(
                    "2D curvilinear ocean/ice grids are not currently supported; "
                    "please use an atmospheric/rectilinear variable."
                )
            lon_vals = np.where(lon_raw > 180.0, lon_raw - 360.0, lon_raw)
            lat_vals = lat_raw

            raw_arr = np.ma.filled(np.ma.asarray(var[:], dtype=float), np.nan)
            raw_units = str(getattr(var, "units", "") or "")
            fill_val = getattr(var, "_FillValue", None)

            grids = np.meshgrid(*[np.arange(s) for s in raw_arr.shape], indexing="ij")
            idx_map = {d: g.ravel() for d, g in zip(dim_names, grids)}
            flat_vals = raw_arr.ravel()

            mask = ~np.isnan(flat_vals)
            if fill_val is not None:
                try:
                    fv = float(fill_val)
                    if np.isfinite(fv):
                        mask &= np.abs(flat_vals - fv) > 1e-6
                except (TypeError, ValueError):
                    pass

            data_dict: Dict[str, Any] = {}
            has_time = time_dim is not None and temporal_resolution != "fixed"
            if has_time and time_dim is not None:
                t_var = ds.variables[time_dim]
                t_vals = np.asarray(t_var[:], dtype=float)
                t_units = str(getattr(t_var, "units", ""))
                t_cal = str(getattr(t_var, "calendar", "standard"))
                yr, mo, dy, dates = _parse_cf_time(t_vals, t_units, t_cal)
                t_idx = idx_map[time_dim][mask]
                data_dict["year"] = yr[t_idx]
                data_dict["month"] = mo[t_idx]
                if temporal_resolution == "daily":
                    data_dict["day"] = dy[t_idx]
                    dates_arr = np.asarray(dates, dtype=object)
                    data_dict["date"] = dates_arr[t_idx].tolist()

            data_dict["latitude"] = lat_vals[idx_map[lat_dim][mask]]
            data_dict["longitude"] = lon_vals[idx_map[lon_dim][mask]]
            data_dict["model"] = model
            data_dict["experiment"] = experiment
            data_dict["variable"] = variable

            if lev_dim is not None:
                lev_var = ds.variables[lev_dim]
                lev_vals = np.asarray(lev_var[:], dtype=float)
                lev_units = str(getattr(lev_var, "units", "") or "").lower()
                if re.search(r"^pa$|pascal", lev_units) or (
                    lev_vals.size > 0 and float(np.nanmax(lev_vals)) > 2000.0
                ):
                    lev_vals = lev_vals / 100.0
                lev_labels = np.array(
                    [str(int(round(lv))) for lv in lev_vals], dtype=object
                )
                data_dict["level"] = lev_labels[idx_map[lev_dim][mask]].tolist()

            vals_kept = flat_vals[mask].copy()
            if convert_units and vals_kept.size > 0:
                if variable in _TEMP_VARS:
                    is_kelvin = bool(
                        re.match(r"^(k|kelvin)$", raw_units.strip(), re.IGNORECASE)
                    ) or (
                        not raw_units.strip() and float(np.nanmedian(vals_kept)) > 100.0
                    )
                    if is_kelvin:
                        vals_kept = vals_kept - 273.15
                elif variable in _FLUX_VARS:
                    is_flux = bool(re.search(r"s-1|/s", raw_units, re.IGNORECASE)) or (
                        not raw_units.strip()
                    )
                    if is_flux:
                        vals_kept = vals_kept * 86400.0

            data_dict["value"] = vals_kept
            frames.append(pd.DataFrame(data_dict))
        finally:
            ds.close()

    if not frames:
        return pd.DataFrame()

    out = pd.concat(frames, ignore_index=True)
    if temporal_resolution != "fixed" and not out.empty:
        if start_year is not None:
            out = out[out["year"] >= start_year]
        if end_year is not None:
            out = out[out["year"] <= end_year]
        if months is not None:
            out = out[out["month"].isin(months)]
    return out.reset_index(drop=True)


def _cmip6_cache_path(request: Dict[str, Any]) -> Path:
    cache_dir = get_cache_dir() / "cmip6"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key_str = json.dumps(request, sort_keys=True, default=str)
    digest = hashlib.md5(key_str.encode(), usedforsecurity=False).hexdigest()
    return cache_dir / f"cmip6_{digest}.zip"


def _download_cmip6_single(
    variable: str,
    experiment: str,
    model: str,
    temporal_resolution: str,
    years: Optional[List[int]],
    months: Optional[List[int]],
    levels: Optional[List[str]],
    area: Optional[List[float]],
    convert_units: bool,
    use_cache: bool,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    request = _build_cmip6_request(
        variable=variable,
        experiment=experiment,
        model=model,
        temporal_resolution=temporal_resolution,
        years=years,
        months=months,
        levels=levels,
        area=area,
    )

    cache_path = _cmip6_cache_path(request)
    with tempfile.TemporaryDirectory(prefix="varunayan_cmip6_") as tmp_dir:
        if use_cache and cache_path.is_file():
            logger.info(
                "Loading CMIP6 %s (%s / %s) from cache.", variable, model, experiment
            )
            archive_path = str(cache_path)
        else:
            ensure_cdsapi_config()
            target_path = os.path.join(
                tmp_dir, f"cmip6_{model}_{experiment}_{variable}.zip"
            )
            last_error: Optional[Exception] = None
            for attempt in range(retry_attempts + 1):
                try:
                    logger.info(
                        "Requesting CMIP6 %s | model=%s | experiment=%s (%s)...",
                        variable,
                        model,
                        experiment,
                        temporal_resolution,
                    )
                    client = cdsapi.Client(quiet=True)
                    client.retrieve(_CMIP6_DATASET, request, target_path)
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    msg = str(exc)
                    if re.search(
                        r"\b401\b|unauthori[sz]ed|authentication", msg, re.IGNORECASE
                    ):
                        raise RuntimeError(
                            f"CDS refused credentials: {msg}. "
                            "Check CDS_API_KEY or ~/.cdsapirc."
                        ) from exc
                    if attempt < retry_attempts:
                        time.sleep(5)
            if last_error is not None:
                raise RuntimeError(
                    f"CMIP6 download failed for {variable} ({model} / {experiment}): "
                    f"{last_error}"
                ) from last_error

            if use_cache:
                tmp_cache = cache_path.with_suffix(".tmp")
                shutil.copy2(target_path, tmp_cache)
                os.replace(tmp_cache, cache_path)
                archive_path = str(cache_path)
            else:
                archive_path = target_path

        nc_files = _extract_nc_files(archive_path, tmp_dir)
        start_yr = min(years) if years else None
        end_yr = max(years) if years else None
        return _read_cmip6_nc(
            nc_files=nc_files,
            variable=variable,
            model=model,
            experiment=experiment,
            temporal_resolution=temporal_resolution,
            convert_units=convert_units,
            start_year=start_yr,
            end_year=end_yr,
            months=months,
        )


def _fetch_cmip6(
    parsed: Dict[str, Any],
    temporal_resolution: str,
    area: Optional[List[float]],
    convert_units: bool,
    use_cache: bool,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    frames: List[pd.DataFrame] = []
    for mdl in parsed["model"]:
        for exp in parsed["experiment"]:
            for var in parsed["variables"]:
                lvls = parsed["levels"] if parsed["requires_level"][var] else None
                df = _download_cmip6_single(
                    variable=var,
                    experiment=exp,
                    model=mdl,
                    temporal_resolution=temporal_resolution,
                    years=parsed["years"],
                    months=parsed["months"],
                    levels=lvls,
                    area=area,
                    convert_units=convert_units,
                    use_cache=use_cache,
                    retry_attempts=retry_attempts,
                )
                frames.append(df)

    has_any_level = any("level" in f.columns for f in frames)
    if has_any_level:
        aligned: List[pd.DataFrame] = []
        for f in frames:
            if "level" not in f.columns:
                f = f.copy()
                val_idx = list(f.columns).index("value")
                f.insert(val_idx, "level", None)
            aligned.append(f)
        frames = aligned

    return pd.concat(frames, ignore_index=True)


def _validate_bbox(north: float, south: float, east: float, west: float) -> None:
    if not (-90.0 <= south < north <= 90.0 and -180.0 <= west < east <= 180.0):
        raise ValueError("Invalid bounding box coordinates.")


def cmip6_bbox(
    variables: Union[str, Sequence[str]],
    experiment: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: Optional[int],
    end_year: Optional[int],
    north: float,
    south: float,
    east: float,
    west: float,
    temporal_resolution: str = "monthly",
    months: Optional[Sequence[int]] = None,
    levels: Optional[Union[str, int, Sequence[Union[str, int]]]] = None,
    convert_units: bool = True,
    use_cache: bool = True,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download CMIP6 projections from Copernicus CDS for a bounding box."""
    parsed = _validate_inputs(
        variables,
        experiment,
        model,
        start_year,
        end_year,
        temporal_resolution,
        months,
        levels,
    )
    _validate_bbox(north, south, east, west)

    area = [float(north), float(west), float(south), float(east)]
    df = _fetch_cmip6(
        parsed,
        temporal_resolution,
        area,
        convert_units,
        use_cache,
        retry_attempts=retry_attempts,
    )
    if df.empty:
        return df

    df = df[
        (df["latitude"] >= south)
        & (df["latitude"] <= north)
        & (df["longitude"] >= west)
        & (df["longitude"] <= east)
    ]
    return df.reset_index(drop=True)


def cmip6_geojson(
    variables: Union[str, Sequence[str]],
    experiment: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: Optional[int],
    end_year: Optional[int],
    geojson_file: str,
    temporal_resolution: str = "monthly",
    months: Optional[Sequence[int]] = None,
    levels: Optional[Union[str, int, Sequence[Union[str, int]]]] = None,
    convert_units: bool = True,
    use_cache: bool = True,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download CMIP6 projections from Copernicus CDS for a GeoJSON polygon."""
    parsed = _validate_inputs(
        variables,
        experiment,
        model,
        start_year,
        end_year,
        temporal_resolution,
        months,
        levels,
    )
    if not os.path.isfile(geojson_file):
        raise FileNotFoundError(f"GeoJSON file not found: {geojson_file}")

    region = gpd.read_file(geojson_file)
    if region.crs is not None and region.crs != "EPSG:4326":
        region = region.to_crs("EPSG:4326")
    xmin, ymin, xmax, ymax = region.total_bounds
    area = [
        min(90.0, float(ymax) + 1.5),
        max(-180.0, float(xmin) - 1.5),
        max(-90.0, float(ymin) - 1.5),
        min(180.0, float(xmax) + 1.5),
    ]

    df = _fetch_cmip6(
        parsed,
        temporal_resolution,
        area,
        convert_units,
        use_cache,
        retry_attempts=retry_attempts,
    )
    if df.empty:
        return df

    return filter_by_geojson(df, region).reset_index(drop=True)


def cmip6_point(
    variables: Union[str, Sequence[str]],
    experiment: Union[str, Sequence[str]],
    model: Union[str, Sequence[str]],
    start_year: Optional[int],
    end_year: Optional[int],
    latitude: float,
    longitude: float,
    temporal_resolution: str = "monthly",
    months: Optional[Sequence[int]] = None,
    levels: Optional[Union[str, int, Sequence[Union[str, int]]]] = None,
    convert_units: bool = True,
    use_cache: bool = True,
    retry_attempts: int = 3,
) -> pd.DataFrame:
    """Download CMIP6 projections from Copernicus CDS at the nearest grid cell to a point."""
    parsed = _validate_inputs(
        variables,
        experiment,
        model,
        start_year,
        end_year,
        temporal_resolution,
        months,
        levels,
    )
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        raise ValueError(
            "Invalid coordinates: latitude must be in [-90, 90] and longitude in [-180, 180]."
        )

    area = [
        min(90.0, float(latitude) + 3.0),
        max(-180.0, float(longitude) - 3.0),
        max(-90.0, float(latitude) - 3.0),
        min(180.0, float(longitude) + 3.0),
    ]
    df = _fetch_cmip6(
        parsed,
        temporal_resolution,
        area,
        convert_units,
        use_cache,
        retry_attempts=retry_attempts,
    )
    if df.empty:
        return df

    parts: List[pd.DataFrame] = []
    for _, grp in df.groupby("model", sort=False):
        pts = grp[["latitude", "longitude"]].drop_duplicates().reset_index(drop=True)
        dists = [
            haversine_km(latitude, longitude, float(plat), float(plon))
            for plat, plon in zip(
                pts["latitude"].to_numpy(dtype=float),
                pts["longitude"].to_numpy(dtype=float),
            )
        ]
        best = pts.iloc[int(np.argmin(dists))]
        parts.append(
            grp[
                (grp["latitude"] == best["latitude"])
                & (grp["longitude"] == best["longitude"])
            ]
        )
    return pd.concat(parts, ignore_index=True)
