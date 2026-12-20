from ..search_and_desc.single_levels_variables import mean_rates_variables

# not in the monthly-means products, so monthly data of these are hourly; as in R
MONTHLY_MEANS_UNSUPPORTED = frozenset(
    {
        "maximum_2m_temperature_since_previous_post_processing",
        "minimum_2m_temperature_since_previous_post_processing",
        "maximum_total_precipitation_rate_since_previous_post_processing",
        "minimum_total_precipitation_rate_since_previous_post_processing",
        "10m_wind_gust_since_previous_post_processing",
        "mx2t",
        "mn2t",
        "mxtpr",
        "mntpr",
        "fg10",
    }
)

# Define variables by aggregation method
sum_vars = [
    "tp",
    "total_precipitation",
    "cp",
    "convective_precipitation",
    "lsp",
    "large_scale_precipitation",
    "sf",
    "snowfall",
    "csf",
    "convective_snowfall",
    "lsf",
    "large_scale_snowfall",
    "ssr",
    "surface_net_solar_radiation",
    "str",
    "surface_net_thermal_radiation",
    "tsr",
    "top_net_solar_radiation",
    "ttr",
    "top_net_thermal_radiation",
    "ssrd",
    "surface_solar_radiation_downwards",
    "strd",
    "surface_thermal_radiation_downwards",
    "tisr",
    "toa_incident_solar_radiation",
    "slhf",
    "surface_latent_heat_flux",
    "sshf",
    "surface_sensible_heat_flux",
    "ewss",
    "eastward_turbulent_surface_stress",
    "nsss",
    "northward_turbulent_surface_stress",
    "ro",
    "runoff",
    "sro",
    "surface_runoff",
    "ssro",
    "sub_surface_runoff",
    "e",
    "evaporation",
    "pev",
    "potential_evaporation",
    "es",
    "snow_evaporation",
    "smlt",
    "snowmelt",
    "bld",
    "boundary_layer_dissipation",
    "gwd",
    "gravity_wave_dissipation",
    "cdir",
    "clear_sky_direct_solar_radiation",
    "clear_sky_direct_solar_radiation_at_surface",
    "uvb",
    "downward_uv_radiation",
    "downward_uv_radiation_at_the_surface",
    "lgws",
    "eastward_gravity_wave_surface_stress",
    "lspf",
    "large_scale_precipitation_fraction",
    "mgws",
    "meridional_gravity_wave_surface_stress",
    "northward_gravity_wave_surface_stress",
    "ssrc",
    "surface_net_solar_radiation_clear_sky",
    "strc",
    "surface_net_thermal_radiation_clear_sky",
    "ssrdc",
    "surface_solar_radiation_downward_clear_sky",
    "strdc",
    "surface_thermal_radiation_downward_clear_sky",
    "tsrc",
    "top_net_solar_radiation_clear_sky",
    "ttrc",
    "top_net_thermal_radiation_clear_sky",
    "fdir",
    "total_sky_direct_solar_radiation",
    "total_sky_direct_solar_radiation_at_surface",
    "vimd",
    "vertically_integrated_moisture_divergence",
]

# Variables that should use max aggregation
max_vars = [
    "mx2t",
    "maximum_2m_temperature",
    "mxtpr",
    "maximum_total_precipitation_rate",
    "fg10",
    "10m_wind_gust",
    "hmax",
    "maximum_individual_wave_height",
    "maximum_2m_temperature_since_previous_post_processing",
    "maximum_total_precipitation_rate_since_previous_post_processing",
    "10m_wind_gust_since_previous_post_processing",
]

# Variables that should use min aggregation
min_vars = [
    "mn2t",
    "minimum_2m_temperature",
    "mntpr",
    "minimum_total_precipitation_rate",
    "minimum_2m_temperature_since_previous_post_processing",
    "minimum_total_precipitation_rate_since_previous_post_processing",
]

# Rate variables that should be averaged when temporally aggregating
rate_vars = [
    "avg_tprate",
    "average_total_precipitation_rate",
    "avg_cpr",
    "average_convective_precipitation_rate",
    "avg_lsprate",
    "average_large_scale_precipitation_rate",
    "avg_sfrate",
    "average_snowfall_rate",
    "crr",
    "convective_rain_rate",
    "lsrr",
    "large_scale_rain_rate",
    "csfr",
    "convective_snowfall_rate",
    "lssfr",
    "large_scale_snowfall_rate",
    "avg_ibld",
    "average_boundary_layer_dissipation",
    "avg_iegwss",
    "average_eastward_gravity_wave_surface_stress",
    "avg_iews",
    "average_eastward_turbulent_surface_stress",
    "avg_ie",
    "average_evaporation_rate",
    "avg_igwd",
    "average_gravity_wave_dissipation",
    "avg_ilspf",
    "average_large_scale_precipitation_fraction",
    "avg_ingwss",
    "average_northward_gravity_wave_surface_stress",
    "avg_inss",
    "average_northward_turbulent_surface_stress",
    "avg_pevr",
    "average_potential_evaporation_rate",
    "avg_rorwe",
    "average_runoff_rate",
    "avg_esrwe",
    "average_snow_evaporation_rate",
    "avg_tsrwe",
    "avg_smr",
    "average_snowmelt_rate",
    "avg_ssurfror",
    "average_sub_surface_runoff_rate",
    "avg_sdirswrf",
    "average_surface_direct_shortwave_radiation_flux",
    "avg_sdirswrfcs",
    "average_surface_direct_shortwave_radiation_flux_clear_sky",
    "avg_sdlwrf",
    "average_surface_downward_long_wave_radiation_flux",
    "avg_sdlwrfcs",
    "average_surface_downward_long_wave_radiation_flux_clear_sky",
    "avg_sdswrf",
    "average_surface_downward_shortwave_radiation_flux",
    "avg_sdswrfcs",
    "average_surface_downward_shortwave_radiation_flux_clear_sky",
    "avg_sduvrf",
    "average_surface_downward_uv_radiation_flux",
    "avg_slhtf",
    "average_surface_latent_heat_flux",
    "avg_snlwrf",
    "average_surface_net_long_wave_radiation_flux",
    "avg_snlwrfcs",
    "average_surface_net_long_wave_radiation_flux_clear_sky",
    "avg_snswrf",
    "average_surface_net_shortwave_radiation_flux",
    "avg_snswrfcs",
    "average_surface_net_shortwave_radiation_flux_clear_sky",
    "avg_surfror",
    "average_surface_runoff_rate",
    "avg_ishf",
    "average_surface_sensible_heat_flux",
    "avg_tdswrf",
    "average_top_downward_shortwave_radiation_flux",
    "avg_tnlwrf",
    "average_top_net_long_wave_radiation_flux",
    "avg_tnlwrfcs",
    "average_top_net_long_wave_radiation_flux_clear_sky",
    "avg_tnswrf",
    "average_top_net_shortwave_radiation_flux",
    "avg_tnswrfcs",
    "average_top_net_shortwave_radiation_flux_clear_sky",
    "avg_vimdf",
    "average_vertically_integrated_moisture_divergence",
    "avg_csfr",
    "avg_lssfr",
    # the names CDS takes in a request
    *(v["name"] for v in mean_rates_variables),
]

# Non-data columns that should be excluded from aggregation
exclude_cols = {
    "latitude",
    "longitude",
    "date",
    "time",
    "hour",
    "expver",
    "number",
    "valid_time",
}


# instantaneous rates and maxima
_INSTANTANEOUS = {
    "hmax", "maximum_individual_wave_height",
    "crr", "convective_rain_rate", "lsrr", "large_scale_rain_rate",
    "csfr", "convective_snowfall_rate", "lssfr", "large_scale_snowfall_rate",
}  # fmt: skip

_sum_vars_lower = {v.lower() for v in sum_vars}
_max_vars_lower = {v.lower() for v in max_vars}
_min_vars_lower = {v.lower() for v in min_vars}
_rate_vars_lower = {v.lower() for v in rate_vars}


def is_sum_var(var_name: str) -> bool:
    """Check if a variable should be summed during aggregation."""
    return var_name.lower() in _sum_vars_lower


def is_max_var(var_name: str) -> bool:
    """Check if a variable should use max during aggregation."""
    return var_name.lower() in _max_vars_lower


def is_min_var(var_name: str) -> bool:
    """Check if a variable should use min during aggregation."""
    return var_name.lower() in _min_vars_lower


def is_rate_var(var_name: str) -> bool:
    """Check if a variable is a rate (should be averaged)."""
    return var_name.lower() in _rate_vars_lower


def is_period_var(var_name: str) -> bool:
    """Whether a value at time t covers the hour before t, as R's .is_period_var().

    Accumulations, mean rates and maxima or minima since the previous
    post-processing: the 00:00 value belongs to the day before.
    """
    return _classify_var(var_name) != "mean" and var_name.lower() not in _INSTANTANEOUS


def _classify_var(var_name: str) -> str:
    """Return the category key for a variable: sum/max/min/rate/mean."""
    if is_sum_var(var_name):
        return "sum"
    elif is_max_var(var_name):
        return "max"
    elif is_min_var(var_name):
        return "min"
    elif is_rate_var(var_name):
        return "rate"
    else:
        return "mean"


def categorize_variables(var_names: list) -> dict:
    """
    Categorize variables by their aggregation method.

    Args:
        var_names: List of variable names

    Returns:
        Dictionary with keys 'sum', 'max', 'min', 'rate', 'mean'
        containing lists of variable names
    """
    result: dict[str, list[str]] = {
        "sum": [],
        "max": [],
        "min": [],
        "rate": [],
        "mean": [],
    }

    for var in var_names:
        result[_classify_var(var)].append(var)

    return result


def get_aggregation_method(var_name: str) -> str:
    """
    Get the recommended aggregation method for a variable.

    Args:
        var_name: Variable name

    Returns:
        Aggregation method: 'sum', 'max', 'min', or 'mean'
    """
    method = _classify_var(var_name)
    # Rate variables are averaged (mean) during aggregation.
    return "mean" if method == "rate" else method
