#' CMIP6 Climate Projections (Copernicus CDS)
#'
#' Functions that download and process Coupled Model Intercomparison Project
#' Phase 6 (CMIP6) climate projections from the Copernicus Climate Data Store
#' (`projections-cmip6`). Supports historical runs and SSP scenarios across 58
#' climate models, 51 variables, and monthly, daily, or fixed temporal
#' resolutions.
#'
#' @references
#' Eyring et al. (2016) Overview of the Coupled Model Intercomparison Project
#' Phase 6 (CMIP6) experimental design and organization. Geosci. Model Dev.
#' 9:1937-1958. \doi{10.5194/gmd-9-1937-2016}
#' @noRd

.CMIP6_DATASET <- "projections-cmip6"
.CMIP6_YEAR_MIN <- 1850L
.CMIP6_YEAR_MAX <- 2300L

.CMIP6_TEMPORAL_RESOLUTIONS <- c("monthly", "daily", "fixed")

.CMIP6_PRESSURE_LEVELS <- c(
  "1", "5", "10", "20", "30", "50", "70", "100", "150",
  "200", "250", "300", "400", "500", "600", "700", "850", "925", "1000"
)

.CMIP6_TEMP_VARS <- c(
  "air_temperature",
  "daily_maximum_near_surface_air_temperature",
  "daily_minimum_near_surface_air_temperature",
  "near_surface_air_temperature",
  "sea_surface_temperature",
  "surface_temperature",
  "surface_temperature_of_sea_ice"
)

.CMIP6_FLUX_VARS <- c(
  "evaporation_including_sublimation_and_transpiration",
  "precipitation",
  "snowfall_flux",
  "total_runoff"
)

#' Variable catalog for Copernicus CDS CMIP6 projections
#'
#' Returns all 51 variables available in the Copernicus CDS `projections-cmip6`
#' dataset together with standard CMIP6 short names, units, pressure-level
#' requirements, and ERA5 equivalents.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `variable`, `cmip6_name`, `description`,
#'   `raw_unit`, `unit`, `requires_level`, `temporal_resolution`,
#'   `era5_equivalent`.
#' @export
#' @examples
#' head(list_cmip6_variables())
list_cmip6_variables <- function(...) {
  data.frame(
    variable = c(
      "air_temperature",
      "capacity_of_soil_to_store_water",
      "daily_maximum_near_surface_air_temperature",
      "daily_minimum_near_surface_air_temperature",
      "eastward_near_surface_wind",
      "eastward_wind",
      "evaporation_including_sublimation_and_transpiration",
      "geopotential_height",
      "grid_cell_area_for_atmospheric_grid_variables",
      "grid_cell_area_for_ocean_variables",
      "land_ice_area_percentage",
      "moisture_in_upper_portion_of_soil_column",
      "near_surface_air_temperature",
      "near_surface_relative_humidity",
      "near_surface_specific_humidity",
      "near_surface_wind_speed",
      "northward_near_surface_wind",
      "northward_wind",
      "percentage_of_the_grid_cell_occupied_by_land_including_lakes",
      "precipitation",
      "relative_humidity",
      "sea_area_percentage",
      "sea_floor_depth_below_geoid",
      "sea_ice_area_percentage_on_ocean_grid",
      "sea_ice_mass_per_area",
      "sea_ice_thickness",
      "sea_level_pressure",
      "sea_surface_height_above_geoid",
      "sea_surface_salinity",
      "sea_surface_temperature",
      "snow_depth",
      "snowfall_flux",
      "specific_humidity",
      "surface_air_pressure",
      "surface_altitude",
      "surface_downward_eastward_wind_stress",
      "surface_downward_northward_wind_stress",
      "surface_downwelling_longwave_radiation",
      "surface_downwelling_shortwave_radiation",
      "surface_snow_amount",
      "surface_temperature",
      "surface_temperature_of_sea_ice",
      "surface_upward_latent_heat_flux",
      "surface_upward_sensible_heat_flux",
      "surface_upwelling_longwave_radiation",
      "surface_upwelling_shortwave_radiation",
      "toa_incident_shortwave_radiation",
      "toa_outgoing_longwave_radiation",
      "toa_outgoing_shortwave_radiation",
      "total_cloud_cover_percentage",
      "total_runoff"
    ),
    cmip6_name = c(
      "ta", "mrsofc", "tasmax", "tasmin", "uas", "ua", "evspsbl", "zg",
      "areacella", "areacello", "sftgif", "mrsos", "tas", "hurs", "huss",
      "sfcWind", "vas", "va", "sftlf", "pr", "hur", "sftof", "deptho",
      "siconc", "simass", "sithick", "psl", "zos", "sos", "tos", "snd",
      "prsn", "hus", "ps", "orog", "tauu", "tauv", "rlds", "rsds", "snw",
      "ts", "tsice", "hfls", "hfss", "rlus", "rsus", "rsdt", "rlut", "rsut",
      "clt", "mrro"
    ),
    description = c(
      "Air temperature",
      "Capacity of soil to store water",
      "Daily maximum near-surface air temperature",
      "Daily minimum near-surface air temperature",
      "Eastward near-surface wind",
      "Eastward wind",
      "Evaporation including sublimation and transpiration",
      "Geopotential height",
      "Grid-cell area for atmospheric grid variables",
      "Grid-cell area for ocean variables",
      "Land ice area percentage",
      "Moisture in upper portion of soil column",
      "Near-surface air temperature",
      "Near-surface relative humidity",
      "Near-surface specific humidity",
      "Near-surface wind speed",
      "Northward near-surface wind",
      "Northward wind",
      "Percentage of the grid cell occupied by land including lakes",
      "Precipitation",
      "Relative humidity",
      "Sea area percentage",
      "Sea floor depth below geoid",
      "Sea-ice area percentage on ocean grid",
      "Sea-ice mass per area",
      "Sea ice thickness",
      "Sea level pressure",
      "Sea surface height above geoid",
      "Sea surface salinity",
      "Sea surface temperature",
      "Snow depth",
      "Snowfall flux",
      "Specific humidity",
      "Surface air pressure",
      "Surface altitude",
      "Surface downward eastward wind stress",
      "Surface downward northward wind stress",
      "Surface downwelling longwave radiation",
      "Surface downwelling shortwave radiation",
      "Surface snow amount",
      "Surface temperature",
      "Surface temperature of sea ice",
      "Surface upward latent heat flux",
      "Surface upward sensible heat flux",
      "Surface upwelling longwave radiation",
      "Surface upwelling shortwave radiation",
      "TOA incident shortwave radiation",
      "TOA outgoing longwave radiation",
      "TOA outgoing shortwave radiation",
      "Total cloud cover percentage",
      "Total runoff"
    ),
    raw_unit = c(
      "K", "kg m-2", "K", "K", "m s-1", "m s-1", "kg m-2 s-1", "m",
      "m2", "m2", "%", "kg m-2", "K", "%", "1", "m s-1", "m s-1", "m s-1",
      "%", "kg m-2 s-1", "%", "%", "m", "%", "kg m-2", "m", "Pa", "m",
      "0.001", "K", "m", "kg m-2 s-1", "1", "Pa", "m", "Pa", "Pa",
      "W m-2", "W m-2", "kg m-2", "K", "K", "W m-2", "W m-2", "W m-2",
      "W m-2", "W m-2", "W m-2", "W m-2", "%", "kg m-2 s-1"
    ),
    unit = c(
      "\u00b0C", "kg m-2", "\u00b0C", "\u00b0C", "m s-1", "m s-1", "mm/day", "m",
      "m2", "m2", "%", "kg m-2", "\u00b0C", "%", "1", "m s-1", "m s-1", "m s-1",
      "%", "mm/day", "%", "%", "m", "%", "kg m-2", "m", "Pa", "m",
      "0.001", "\u00b0C", "m", "mm/day", "1", "Pa", "m", "Pa", "Pa",
      "W m-2", "W m-2", "kg m-2", "\u00b0C", "\u00b0C", "W m-2", "W m-2", "W m-2",
      "W m-2", "W m-2", "W m-2", "W m-2", "%", "mm/day"
    ),
    requires_level = c(
      TRUE, FALSE, FALSE, FALSE, FALSE, TRUE, FALSE, TRUE,
      FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE,
      FALSE, TRUE, FALSE, FALSE, TRUE, FALSE, FALSE, FALSE,
      FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE,
      TRUE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE,
      FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE, FALSE,
      FALSE, FALSE, FALSE
    ),
    temporal_resolution = c(
      "monthly, daily", "fixed", "monthly, daily", "monthly, daily",
      "monthly, daily", "monthly, daily", "monthly", "monthly, daily",
      "fixed", "fixed", "fixed", "monthly, daily", "monthly, daily",
      "monthly, daily", "monthly, daily", "monthly, daily", "monthly, daily",
      "monthly, daily", "fixed", "monthly, daily", "monthly, daily", "fixed",
      "fixed", "monthly, daily", "monthly", "monthly", "monthly, daily",
      "monthly", "monthly", "monthly, daily", "monthly", "monthly, daily",
      "monthly, daily", "monthly", "fixed", "monthly", "monthly",
      "monthly, daily", "monthly, daily", "monthly, daily", "monthly",
      "monthly", "monthly, daily", "monthly, daily", "monthly, daily",
      "monthly, daily", "monthly", "monthly, daily", "monthly",
      "monthly, daily", "monthly, daily"
    ),
    era5_equivalent = c(
      "temperature", NA_character_,
      "maximum_2m_temperature_since_previous_post_processing",
      "minimum_2m_temperature_since_previous_post_processing",
      "10m_u_component_of_wind", "u_component_of_wind", "evaporation",
      "geopotential", NA_character_, NA_character_, NA_character_,
      "volumetric_soil_water_layer_1", "2m_temperature", NA_character_,
      NA_character_, NA_character_, "10m_v_component_of_wind",
      "v_component_of_wind", NA_character_, "total_precipitation",
      "relative_humidity", NA_character_, NA_character_, NA_character_,
      NA_character_, NA_character_, "mean_sea_level_pressure", NA_character_,
      NA_character_, "sea_surface_temperature", "snow_depth", "snowfall",
      "specific_humidity", "surface_pressure", NA_character_, NA_character_,
      NA_character_, "surface_thermal_radiation_downwards",
      "surface_solar_radiation_downwards", NA_character_, "skin_temperature",
      NA_character_, "surface_latent_heat_flux", "surface_sensible_heat_flux",
      NA_character_, NA_character_, NA_character_, NA_character_,
      NA_character_, "total_cloud_cover", "runoff"
    ),
    stringsAsFactors = FALSE
  )
}

#' Model catalog for Copernicus CDS CMIP6 projections
#'
#' Returns all 58 Global Climate Models (GCMs) available in the Copernicus CDS
#' `projections-cmip6` dataset.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `model`, `label`, `country`.
#' @export
#' @examples
#' head(list_cmip6_models())
list_cmip6_models <- function(...) {
  data.frame(
    model = c(
      "access_cm2", "access_esm1_5", "awi_cm_1_1_mr", "awi_esm_1_1_lr",
      "bcc_csm2_mr", "bcc_esm1", "cams_csm1_0", "canesm5", "canesm5_canoe",
      "cesm2", "cesm2_fv2", "cesm2_waccm", "cesm2_waccm_fv2", "ciesm",
      "cmcc_cm2_hr4", "cmcc_cm2_sr5", "cmcc_esm2", "cnrm_cm6_1",
      "cnrm_cm6_1_hr", "cnrm_esm2_1", "e3sm_1_0", "e3sm_1_1", "e3sm_1_1_eca",
      "ec_earth3", "ec_earth3_aerchem", "ec_earth3_cc", "ec_earth3_veg",
      "ec_earth3_veg_lr", "fgoals_f3_l", "fgoals_g3", "fio_esm_2_0",
      "gfdl_esm4", "giss_e2_1_g", "giss_e2_1_h", "hadgem3_gc31_ll",
      "hadgem3_gc31_mm", "iitm_esm", "inm_cm4_8", "inm_cm5_0",
      "ipsl_cm5a2_inca", "ipsl_cm6a_lr", "kace_1_0_g", "kiost_esm",
      "mcm_ua_1_0", "miroc6", "miroc_es2h", "miroc_es2l", "mpi_esm_1_2_ham",
      "mpi_esm1_2_hr", "mpi_esm1_2_lr", "mri_esm2_0", "nesm3", "norcpm1",
      "noresm2_lm", "noresm2_mm", "sam0_unicon", "taiesm1", "ukesm1_0_ll"
    ),
    label = c(
      "ACCESS-CM2 (Australia)", "ACCESS-ESM1-5 (Australia)",
      "AWI-CM-1-1-MR (Germany)", "AWI-ESM-1-1-LR (Germany)",
      "BCC-CSM2-MR (China)", "BCC-ESM1 (China)", "CAMS-CSM1-0 (China)",
      "CanESM5 (Canada)", "CanESM5-CanOE (Canada)", "CESM2 (USA)",
      "CESM2-FV2 (USA)", "CESM2-WACCM (USA)", "CESM2-WACCM-FV2 (USA)",
      "CIESM (China)", "CMCC-CM2-HR4 (Italy)", "CMCC-CM2-SR5 (Italy)",
      "CMCC-ESM2 (Italy)", "CNRM-CM6-1 (France)", "CNRM-CM6-1-HR (France)",
      "CNRM-ESM2-1 (France)", "E3SM-1-0 (USA)", "E3SM-1-1 (USA)",
      "E3SM-1-1-ECA (USA)", "EC-Earth3 (Europe)",
      "EC-Earth3-AerChem (Europe)", "EC-Earth3-CC (Europe)",
      "EC-Earth3-Veg (Europe)", "EC-Earth3-Veg-LR (Europe)",
      "FGOALS-f3-L (China)", "FGOALS-g3 (China)", "FIO-ESM-2-0 (China)",
      "GFDL-ESM4 (USA)", "GISS-E2-1-G (USA)", "GISS-E2-1-H (USA)",
      "HadGEM3-GC31-LL (UK)", "HadGEM3-GC31-MM (UK)", "IITM-ESM (India)",
      "INM-CM4-8 (Russia)", "INM-CM5-0 (Russia)", "IPSL-CM5A2-INCA (France)",
      "IPSL-CM6A-LR (France)", "KACE-1-0-G (South Korea)",
      "KIOST-ESM (South Korea)", "MCM-UA-1-0 (USA)", "MIROC6 (Japan)",
      "MIROC-ES2H (Japan)", "MIROC-ES2L (Japan)",
      "MPI-ESM-1-2-HAM (Switzerland)", "MPI-ESM1-2-HR (Germany)",
      "MPI-ESM1-2-LR (Germany)", "MRI-ESM2-0 (Japan)", "NESM3 (China)",
      "NorCPM1 (Norway)", "NorESM2-LM (Norway)", "NorESM2-MM (Norway)",
      "SAM0-UNICON (South Korea)", "TaiESM1", "UKESM1-0-LL"
    ),
    country = c(
      "Australia", "Australia", "Germany", "Germany", "China", "China",
      "China", "Canada", "Canada", "USA", "USA", "USA", "USA", "China",
      "Italy", "Italy", "Italy", "France", "France", "France", "USA", "USA",
      "USA", "Europe", "Europe", "Europe", "Europe", "Europe", "China",
      "China", "China", "USA", "USA", "USA", "UK", "UK", "India", "Russia",
      "Russia", "France", "France", "South Korea", "South Korea", "USA",
      "Japan", "Japan", "Japan", "Switzerland", "Germany", "Germany",
      "Japan", "China", "Norway", "Norway", "Norway", "South Korea",
      "Taiwan", "UK"
    ),
    stringsAsFactors = FALSE
  )
}

#' Experiment catalog for Copernicus CDS CMIP6 projections
#'
#' Returns all 9 experiments (historical and Shared Socioeconomic Pathways)
#' available in the Copernicus CDS `projections-cmip6` dataset.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `experiment`, `label`, `start_year`,
#'   `end_year`, `description`.
#' @export
#' @examples
#' list_cmip6_experiments()
list_cmip6_experiments <- function(...) {
  data.frame(
    experiment = c(
      "historical", "ssp1_1_9", "ssp1_2_6", "ssp4_3_4", "ssp5_3_4os",
      "ssp2_4_5", "ssp4_6_0", "ssp3_7_0", "ssp5_8_5"
    ),
    label = c(
      "Historical", "SSP1-1.9", "SSP1-2.6", "SSP4-3.4", "SSP5-3.4OS",
      "SSP2-4.5", "SSP4-6.0", "SSP3-7.0", "SSP5-8.5"
    ),
    start_year = c(
      1850L, 2015L, 2015L, 2015L, 2015L, 2015L, 2015L, 2015L, 2015L
    ),
    end_year = c(
      2014L, 2100L, 2100L, 2100L, 2100L, 2100L, 2100L, 2100L, 2100L
    ),
    description = c(
      "Historical climate simulation forced by observed greenhouse gases and aerosols",
      "Very low greenhouse gas emissions (~1.5\u00b0C stabilization, sustainability)",
      "Low greenhouse gas emissions (~2.0\u00b0C stabilization, sustainability)",
      "Low-to-moderate radiative forcing (3.4 W m-2, inequality pathway)",
      "Overshoot pathway peaking near SSP5-8.5 before net-negative decline to 3.4 W m-2",
      "Intermediate greenhouse gas emissions (middle-of-the-road, 4.5 W m-2)",
      "Intermediate-to-high forcing (6.0 W m-2, inequality pathway)",
      "High greenhouse gas emissions (regional rivalry, 7.0 W m-2)",
      "Very high greenhouse gas emissions (fossil-fueled development, 8.5 W m-2)"
    ),
    stringsAsFactors = FALSE
  )
}

# ---- Internal helpers ----

.cmip6_haversine_km <- function(lat1, lon1, lat2, lon2) {
  p1 <- lat1 * pi / 180
  p2 <- lat2 * pi / 180
  dp <- (lat2 - lat1) * pi / 180
  dl <- (lon2 - lon1) * pi / 180
  a <- sin(dp / 2)^2 + cos(p1) * cos(p2) * sin(dl / 2)^2
  6371.0 * 2 * asin(pmin(1, sqrt(a)))
}

.validate_cmip6_inputs <- function(variables, experiment, model,
                                   start_year, end_year,
                                   temporal_resolution, months, levels) {
  if (!is.character(temporal_resolution) || length(temporal_resolution) != 1L ||
      !temporal_resolution %in% .CMIP6_TEMPORAL_RESOLUTIONS) {
    stop(
      "Invalid temporal_resolution: must be one of ",
      paste(.CMIP6_TEMPORAL_RESOLUTIONS, collapse = ", "),
      call. = FALSE
    )
  }

  var_table <- list_cmip6_variables()
  variables <- unique(as.character(variables))
  if (length(variables) == 0L || anyNA(variables)) {
    stop("variables must be a non-empty character vector.", call. = FALSE)
  }
  bad_vars <- setdiff(variables, var_table$variable)
  if (length(bad_vars) > 0L) {
    stop(
      "Invalid CMIP6 variable(s): ", paste(bad_vars, collapse = ", "),
      ". See list_cmip6_variables().",
      call. = FALSE
    )
  }

  exps <- list_cmip6_experiments()$experiment
  experiment <- unique(as.character(experiment))
  if (length(experiment) == 0L || anyNA(experiment)) {
    stop("experiment must be a non-empty character vector.", call. = FALSE)
  }
  bad_exps <- setdiff(experiment, exps)
  if (length(bad_exps) > 0L) {
    stop(
      "Invalid CMIP6 experiment(s): ", paste(bad_exps, collapse = ", "),
      ". See list_cmip6_experiments().",
      call. = FALSE
    )
  }

  models <- list_cmip6_models()$model
  model <- unique(as.character(model))
  if (length(model) == 0L || anyNA(model)) {
    stop("model must be a non-empty character vector.", call. = FALSE)
  }
  bad_models <- setdiff(model, models)
  if (length(bad_models) > 0L) {
    stop(
      "Invalid CMIP6 model(s): ", paste(bad_models, collapse = ", "),
      ". See list_cmip6_models().",
      call. = FALSE
    )
  }

  # Resolution vs variable compatibility
  for (v in variables) {
    allowed <- trimws(strsplit(var_table$temporal_resolution[var_table$variable == v], ",")[[1]])
    if (!temporal_resolution %in% allowed) {
      stop(
        sprintf(
          "Variable '%s' does not support temporal_resolution = '%s' (supported: %s).",
          v, temporal_resolution, paste(allowed, collapse = ", ")
        ),
        call. = FALSE
      )
    }
  }

  # Year and month validation
  if (temporal_resolution == "fixed") {
    years <- NULL
    months_norm <- NULL
  } else {
    if (is.null(start_year) || is.null(end_year)) {
      stop("start_year and end_year are required when temporal_resolution is 'monthly' or 'daily'.", call. = FALSE)
    }
    start_year <- as.integer(start_year)
    end_year <- as.integer(end_year)
    if (is.na(start_year) || is.na(end_year) || start_year > end_year) {
      stop("start_year must be an integer <= end_year.", call. = FALSE)
    }
    if (start_year < .CMIP6_YEAR_MIN || end_year > .CMIP6_YEAR_MAX) {
      stop(
        sprintf(
          "Years must lie within %d-%d; requested %d-%d.",
          .CMIP6_YEAR_MIN, .CMIP6_YEAR_MAX, start_year, end_year
        ),
        call. = FALSE
      )
    }
    years <- seq.int(start_year, end_year)
    if (is.null(months)) months <- 1:12
    months_int <- sort(unique(as.integer(months)))
    if (length(months_int) == 0L || anyNA(months_int) || any(months_int < 1L | months_int > 12L)) {
      stop("months must contain integers between 1 and 12.", call. = FALSE)
    }
    months_norm <- months_int
  }

  # Pressure level validation
  lvl_needed <- var_table$requires_level[match(variables, var_table$variable)]
  levels_norm <- NULL
  if (!is.null(levels)) {
    levels_norm <- as.character(levels)
    bad_lvls <- setdiff(levels_norm, .CMIP6_PRESSURE_LEVELS)
    if (length(bad_lvls) > 0L) {
      stop(
        "Invalid CMIP6 pressure level(s): ", paste(bad_lvls, collapse = ", "),
        ". Valid levels (hPa): ", paste(.CMIP6_PRESSURE_LEVELS, collapse = ", "),
        call. = FALSE
      )
    }
  }
  if (any(lvl_needed) && is.null(levels_norm)) {
    stop(
      "Pressure-level variable(s) (",
      paste(variables[lvl_needed], collapse = ", "),
      ") require the `levels` argument (e.g. levels = c('850', '500')).",
      call. = FALSE
    )
  }

  list(
    variables = variables,
    experiment = experiment,
    model = model,
    years = years,
    months = months_norm,
    levels = levels_norm,
    requires_level = setNames(lvl_needed, variables)
  )
}

#' Build a single Copernicus CDS projections-cmip6 request payload
#' @noRd
.build_cmip6_request <- function(variable, experiment, model,
                                 temporal_resolution = "monthly",
                                 years = NULL, months = NULL,
                                 levels = NULL, area = NULL,
                                 target = "cmip6_download.zip") {
  req <- list(
    temporal_resolution = temporal_resolution,
    experiment = experiment,
    variable = variable,
    model = model,
    dataset_short_name = .CMIP6_DATASET,
    target = target
  )

  if (temporal_resolution != "fixed") {
    req$year <- as.list(as.character(years))
    req$month <- as.list(sprintf("%02d", as.integer(months)))
  }

  var_table <- list_cmip6_variables()
  needs_level <- isTRUE(var_table$requires_level[match(variable, var_table$variable)])
  if (needs_level && !is.null(levels)) {
    req$level <- as.list(as.character(levels))
  }

  if (!is.null(area)) {
    req$area <- as.numeric(area)
  }

  req
}

#' Parse CF-compliant NetCDF time values across CMIP6 calendars
#'
#' Handles standard/gregorian/proleptic_gregorian, 365_day/noleap,
#' 366_day/all_leap, and 360_day calendars without external packages.
#' @return data.frame with integer columns `year`, `month`, `day`, and character `date`.
#' @noRd
.parse_cf_time <- function(time_vals, time_units, calendar = "standard") {
  cal <- tolower(trimws(if (is.null(calendar) || !nzchar(calendar)) "standard" else calendar))
  units_clean <- trimws(time_units)

  m <- regexec(
    "^\\s*(seconds?|minutes?|hours?|days?|months?)\\s+since\\s+(\\d{4})-(\\d{1,2})-(\\d{1,2})(?:[T\\s]+(\\d{1,2}):(\\d{1,2})(?::(\\d{1,2}(?:\\.\\d+)?))?)?",
    units_clean,
    ignore.case = TRUE
  )
  parts <- regmatches(units_clean, m)[[1]]
  if (length(parts) < 5L) {
    stop("Unsupported CF time units in CMIP6 NetCDF file: ", time_units, call. = FALSE)
  }

  unit_kind <- tolower(sub("s$", "", parts[2]))
  y0 <- as.integer(parts[3])
  m0 <- as.integer(parts[4])
  d0 <- as.integer(parts[5])
  h0 <- if (length(parts) >= 6L && nzchar(parts[6])) as.numeric(parts[6]) else 0
  min0 <- if (length(parts) >= 7L && nzchar(parts[7])) as.numeric(parts[7]) else 0
  s0 <- if (length(parts) >= 8L && nzchar(parts[8])) as.numeric(parts[8]) else 0

  tv <- as.numeric(time_vals)

  if (unit_kind == "month") {
    total_m <- y0 * 12L + (m0 - 1L) + as.integer(round(tv))
    yr <- total_m %/% 12L
    mo <- total_m %% 12L + 1L
    dy <- rep(d0, length(yr))
    return(data.frame(
      year = as.integer(yr),
      month = as.integer(mo),
      day = as.integer(dy),
      date = sprintf("%04d-%02d-%02d", yr, mo, dy),
      stringsAsFactors = FALSE
    ))
  }

  # Convert offset to fractional days from base date midnight
  base_frac_day <- (h0 * 3600 + min0 * 60 + s0) / 86400
  scale_to_days <- switch(unit_kind,
    day = 1,
    hour = 1 / 24,
    minute = 1 / 1440,
    second = 1 / 86400
  )
  day_offsets <- floor(tv * scale_to_days + base_frac_day + 1e-9)

  if (cal == "360_day") {
    base_ord <- y0 * 360 + (m0 - 1) * 30 + (d0 - 1)
    ord <- base_ord + day_offsets
    yr <- floor(ord / 360)
    rem <- ord - yr * 360
    mo <- floor(rem / 30) + 1
    dy <- (rem - (mo - 1) * 30) + 1
  } else if (cal %in% c("365_day", "noleap", "366_day", "all_leap")) {
    dpm <- if (cal %in% c("365_day", "noleap")) {
      c(31L, 28L, 31L, 30L, 31L, 30L, 31L, 31L, 30L, 31L, 30L, 31L)
    } else {
      c(31L, 29L, 31L, 30L, 31L, 30L, 31L, 31L, 30L, 31L, 30L, 31L)
    }
    yr_len <- sum(dpm)
    cum_dpm <- c(0L, cumsum(dpm))
    base_ord <- y0 * yr_len + cum_dpm[m0] + (d0 - 1L)
    ord <- base_ord + day_offsets
    yr <- floor(ord / yr_len)
    doy <- ord - yr * yr_len # 0 .. yr_len - 1
    mo <- findInterval(doy, cum_dpm[-length(cum_dpm)])
    dy <- doy - cum_dpm[mo] + 1
  } else {
    # Standard / Gregorian / Proleptic Gregorian / Julian fallback
    base_date <- as.Date(sprintf("%04d-%02d-%02d", y0, m0, d0))
    dates <- base_date + day_offsets
    yr <- as.integer(format(dates, "%Y"))
    mo <- as.integer(format(dates, "%m"))
    dy <- as.integer(format(dates, "%d"))
  }

  data.frame(
    year = as.integer(yr),
    month = as.integer(mo),
    day = as.integer(dy),
    date = sprintf("%04d-%02d-%02d", as.integer(yr), as.integer(mo), as.integer(dy)),
    stringsAsFactors = FALSE
  )
}

#' Extract all .nc files from a downloaded CDS CMIP6 archive (or return .nc path)
#' @noRd
.extract_cmip6_nc_files <- function(downloaded_file, extract_dir) {
  if (!file.exists(downloaded_file)) {
    stop("Downloaded CMIP6 file not found: ", downloaded_file, call. = FALSE)
  }

  # Detect ZIP by magic bytes PK\x03\x04 or extension
  sig <- readBin(downloaded_file, what = "raw", n = 4L)
  is_zip <- tolower(tools::file_ext(downloaded_file)) == "zip" ||
    (length(sig) >= 2L && identical(sig[1:2], as.raw(c(0x50, 0x4b))))

  if (!is_zip) {
    return(downloaded_file)
  }

  sub_dir <- tempfile("cmip6_unzip_", tmpdir = extract_dir)
  dir.create(sub_dir, recursive = TRUE, showWarnings = FALSE)
  utils::unzip(downloaded_file, exdir = sub_dir)
  nc_files <- sort(list.files(sub_dir, pattern = "\\.nc4?$", full.names = TRUE, recursive = TRUE))
  if (length(nc_files) == 0L) {
    stop("No NetCDF (.nc) files found inside the downloaded CMIP6 archive.", call. = FALSE)
  }
  nc_files
}

#' Read one or more CMIP6 NetCDF files into a tidy data.frame
#' @noRd
.read_cmip6_nc <- function(nc_files, variable, model, experiment,
                           temporal_resolution = "monthly",
                           convert_units = TRUE,
                           start_year = NULL, end_year = NULL,
                           months = NULL) {
  var_table <- list_cmip6_variables()
  short_name <- var_table$cmip6_name[match(variable, var_table$variable)]

  frames <- lapply(nc_files, function(nc_path) {
    nc <- ncdf4::nc_open(nc_path)
    on.exit(ncdf4::nc_close(nc), add = TRUE)

    # Identify climate data variable (ignore bounds/coordinate auxiliary vars)
    all_vars <- names(nc$var)
    ignore_pattern <- "(_bnds|_bounds|^lat|^lon|^time|^plev|^lev|^height|^vertices|^type)"
    if (!is.na(short_name) && short_name %in% all_vars) {
      data_var <- short_name
    } else if (variable %in% all_vars) {
      data_var <- variable
    } else {
      cand <- all_vars[!grepl(ignore_pattern, all_vars, ignore.case = TRUE)]
      if (length(cand) == 0L) {
        stop(
          "Could not identify data variable in CMIP6 NetCDF file. Available: ",
          paste(all_vars, collapse = ", "),
          call. = FALSE
        )
      }
      data_var <- cand[1L]
    }

    dim_names <- vapply(nc$var[[data_var]]$dim, function(d) d$name, character(1))
    lat_dim <- intersect(c("lat", "latitude", "y", "j"), dim_names)[1L]
    lon_dim <- intersect(c("lon", "longitude", "x", "i"), dim_names)[1L]
    time_dim <- intersect(c("time", "valid_time"), dim_names)[1L]
    lev_dim <- intersect(c("plev", "level", "lev", "pressure_level"), dim_names)[1L]

    if (is.na(lat_dim) || is.na(lon_dim)) {
      stop("CMIP6 NetCDF file does not have recognizable latitude/longitude dimensions.", call. = FALSE)
    }

    lat_name <- if ("lat" %in% c(names(nc$dim), names(nc$var))) "lat" else if ("latitude" %in% c(names(nc$dim), names(nc$var))) "latitude" else lat_dim
    lon_name <- if ("lon" %in% c(names(nc$dim), names(nc$var))) "lon" else if ("longitude" %in% c(names(nc$dim), names(nc$var))) "longitude" else lon_dim

    lat_vals <- ncdf4::ncvar_get(nc, lat_name)
    lon_vals <- ncdf4::ncvar_get(nc, lon_name)
    if (length(dim(lat_vals)) == 2L || length(dim(lon_vals)) == 2L) {
      stop("2D curvilinear ocean/ice grids are not currently supported; please use an atmospheric/rectilinear variable.", call. = FALSE)
    }
    lat_vals <- as.numeric(lat_vals)
    lon_vals <- as.numeric(lon_vals)
    # Normalize 0..360 longitudes to -180..180
    lon_vals <- ifelse(lon_vals > 180, lon_vals - 360, lon_vals)

    raw_vals <- ncdf4::ncvar_get(nc, data_var, collapse_degen = FALSE)
    raw_units_att <- ncdf4::ncatt_get(nc, data_var, "units")
    raw_units <- if (isTRUE(raw_units_att$hasatt)) as.character(raw_units_att$value) else ""
    fill_att <- ncdf4::ncatt_get(nc, data_var, "_FillValue")
    fill_val <- if (isTRUE(fill_att$hasatt)) fill_att$value else NULL

    # Build index grid matching exact dimension order of raw_vals
    dim_lens <- dim(raw_vals)
    if (is.null(dim_lens)) dim_lens <- length(raw_vals)
    idx_list <- lapply(dim_lens, seq_len)
    names(idx_list) <- dim_names
    grid <- do.call(expand.grid, c(idx_list, list(KEEP.OUT.ATTRS = FALSE)))
    grid$value <- as.numeric(raw_vals)

    grid$latitude <- lat_vals[grid[[lat_dim]]]
    grid$longitude <- lon_vals[grid[[lon_dim]]]

    has_level <- !is.na(lev_dim)
    if (has_level) {
      lev_vals <- as.numeric(ncdf4::ncvar_get(nc, lev_dim))
      lev_units_att <- ncdf4::ncatt_get(nc, lev_dim, "units")
      lev_units <- if (isTRUE(lev_units_att$hasatt)) tolower(as.character(lev_units_att$value)) else ""
      if (grepl("^pa$|pascal", lev_units) || (length(lev_vals) > 0L && max(lev_vals, na.rm = TRUE) > 2000)) {
        lev_vals <- lev_vals / 100
      }
      grid$level <- as.character(round(lev_vals[grid[[lev_dim]]]))
    }

    has_time <- !is.na(time_dim) && temporal_resolution != "fixed"
    if (has_time) {
      t_vals <- ncdf4::ncvar_get(nc, time_dim)
      t_units <- ncdf4::ncatt_get(nc, time_dim, "units")$value
      cal_att <- ncdf4::ncatt_get(nc, time_dim, "calendar")
      cal_str <- if (isTRUE(cal_att$hasatt)) as.character(cal_att$value) else "standard"
      t_df <- .parse_cf_time(t_vals, t_units, cal_str)
      t_idx <- grid[[time_dim]]
      grid$year <- t_df$year[t_idx]
      grid$month <- t_df$month[t_idx]
      if (temporal_resolution == "daily") {
        grid$day <- t_df$day[t_idx]
        grid$date <- t_df$date[t_idx]
      }
    }

    # Drop missing and fill values
    keep <- !is.na(grid$value)
    if (!is.null(fill_val) && is.numeric(fill_val) && is.finite(fill_val)) {
      keep <- keep & abs(grid$value - fill_val) > 1e-6
    }
    grid <- grid[keep, , drop = FALSE]

    # Unit conversion
    if (isTRUE(convert_units) && nrow(grid) > 0L) {
      if (variable %in% .CMIP6_TEMP_VARS) {
        is_kelvin <- grepl("^k$|kelvin", trimws(raw_units), ignore.case = TRUE) ||
          (!nzchar(raw_units) && stats::median(grid$value, na.rm = TRUE) > 100)
        if (is_kelvin) {
          grid$value <- grid$value - 273.15
        }
      } else if (variable %in% .CMIP6_FLUX_VARS) {
        is_flux <- grepl("s-1|/s", raw_units, ignore.case = TRUE) || !nzchar(raw_units)
        if (is_flux) {
          grid$value <- grid$value * 86400
        }
      }
    }

    grid$model <- model
    grid$experiment <- experiment
    grid$variable <- variable

    keep_cols <- if (temporal_resolution == "fixed") {
      c("latitude", "longitude", "model", "experiment", "variable", "value")
    } else if (temporal_resolution == "daily") {
      c("year", "month", "day", "date", "latitude", "longitude", "model", "experiment", "variable",
        if (has_level) "level", "value")
    } else {
      c("year", "month", "latitude", "longitude", "model", "experiment", "variable",
        if (has_level) "level", "value")
    }
    grid[, keep_cols, drop = FALSE]
  })

  out <- do.call(rbind, frames)
  if (temporal_resolution != "fixed" && nrow(out) > 0L) {
    if (!is.null(start_year)) out <- out[out$year >= start_year, , drop = FALSE]
    if (!is.null(end_year)) out <- out[out$year <= end_year, , drop = FALSE]
    if (!is.null(months)) out <- out[out$month %in% months, , drop = FALSE]
  }
  rownames(out) <- NULL
  out
}

#' Download one CMIP6 (model, experiment, variable) request from Copernicus CDS
#' @noRd
.download_cmip6_single <- function(variable, experiment, model,
                                   temporal_resolution, years, months,
                                   levels, area, convert_units,
                                   output_dir, use_cache,
                                   timeout = 1800, retry_attempts = 3) {
  cache_key <- .source_cache_key(list(
    source = "cmip6",
    variable = variable,
    experiment = experiment,
    model = model,
    temporal_resolution = temporal_resolution,
    years = years,
    months = months,
    levels = levels,
    area = if (!is.null(area)) round(as.numeric(area), 3) else NULL,
    convert_units = isTRUE(convert_units)
  ))

  if (isTRUE(use_cache)) {
    cached <- check_cache(cache_key)
    if (!is.null(cached)) {
      message(sprintf("Loading CMIP6 %s (%s / %s) from cache.", variable, model, experiment))
      return(readRDS(cached))
    }
  }

  .require_cds_credentials()
  ensure_output_dir(output_dir)

  target_name <- sprintf("cmip6_%s_%s_%s.zip", model, experiment, variable)
  request <- .build_cmip6_request(
    variable = variable,
    experiment = experiment,
    model = model,
    temporal_resolution = temporal_resolution,
    years = years,
    months = months,
    levels = levels,
    area = area,
    target = target_name
  )

  message(sprintf(
    "Requesting CMIP6 %s | model: %s | experiment: %s (%s)...",
    variable, model, experiment, temporal_resolution
  ))

  downloaded_file <- NULL
  last_error <- NULL
  failures <- 0L
  rate_limit_hits <- 0L
  max_rate_limit_hits <- 20L

  repeat {
    if (failures > 0L) {
      message(sprintf("Retry attempt %d/%d", failures, retry_attempts))
      Sys.sleep(5)
    }

    downloaded_file <- tryCatch(
      {
        result <- if (requireNamespace("R.utils", quietly = TRUE)) {
          R.utils::withTimeout(
            ecmwfr::wf_request(
              request = request,
              transfer = TRUE,
              path = output_dir
            ),
            timeout = timeout,
            onTimeout = "error"
          )
        } else {
          ecmwfr::wf_request(
            request = request,
            transfer = TRUE,
            path = output_dir
          )
        }
        .cds_result_path(result)
      },
      error = function(e) e
    )

    if (inherits(downloaded_file, "error")) {
      last_error <- downloaded_file
      downloaded_file <- NULL
    }

    if (!is.null(downloaded_file) && file.exists(downloaded_file)) break

    if (!is.null(last_error)) {
      if (.is_cds_auth_error(last_error$message)) {
        .stop_cds_auth_failed()
      } else if (grepl("rate.limit|429", last_error$message, ignore.case = TRUE)) {
        rate_limit_hits <- rate_limit_hits + 1L
        if (rate_limit_hits > max_rate_limit_hits) {
          stop("CDS rate-limit retries exceeded. Try again later.", call. = FALSE)
        }
        wait_secs <- suppressWarnings(as.numeric(sub(".*wait (\\d+) seconds.*", "\\1", last_error$message)))
        if (is.na(wait_secs)) wait_secs <- 60
        warning(sprintf("CDS rate limit (%d/%d). Waiting %s seconds...", rate_limit_hits, max_rate_limit_hits, wait_secs), call. = FALSE)
        Sys.sleep(wait_secs)
        next
      }
    }

    failures <- failures + 1L
    if (failures > retry_attempts) {
      err_msg <- if (!is.null(last_error)) last_error$message else "unknown error"
      stop(
        sprintf(
          "CMIP6 download failed for %s (%s / %s) after %d attempt(s): %s",
          variable, model, experiment, failures, err_msg
        ),
        call. = FALSE
      )
    }
  }

  nc_files <- .extract_cmip6_nc_files(downloaded_file, output_dir)
  start_yr <- if (!is.null(years)) min(years) else NULL
  end_yr <- if (!is.null(years)) max(years) else NULL
  data <- .read_cmip6_nc(
    nc_files = nc_files,
    variable = variable,
    model = model,
    experiment = experiment,
    temporal_resolution = temporal_resolution,
    convert_units = convert_units,
    start_year = start_yr,
    end_year = end_yr,
    months = months
  )

  if (isTRUE(use_cache)) {
    rds_file <- tempfile(fileext = ".rds")
    on.exit(unlink(rds_file), add = TRUE)
    saveRDS(data, rds_file)
    tryCatch(
      save_to_cache(rds_file, cache_key),
      error = function(e) warning("Cannot save CMIP6 data to cache: ", e$message, call. = FALSE)
    )
  }

  data
}

.fetch_cmip6 <- function(parsed, temporal_resolution, area, convert_units,
                         output_dir, use_cache, timeout, retry_attempts) {
  combos <- expand.grid(
    model = parsed$model,
    experiment = parsed$experiment,
    variable = parsed$variables,
    stringsAsFactors = FALSE
  )

  frames <- lapply(seq_len(nrow(combos)), function(i) {
    v <- combos$variable[i]
    lvls <- if (isTRUE(parsed$requires_level[[v]])) parsed$levels else NULL
    .download_cmip6_single(
      variable = v,
      experiment = combos$experiment[i],
      model = combos$model[i],
      temporal_resolution = temporal_resolution,
      years = parsed$years,
      months = parsed$months,
      levels = lvls,
      area = area,
      convert_units = convert_units,
      output_dir = output_dir,
      use_cache = use_cache,
      timeout = timeout,
      retry_attempts = retry_attempts
    )
  })

  has_any_level <- any(vapply(frames, function(f) "level" %in% names(f), logical(1)))
  if (has_any_level) {
    frames <- lapply(frames, function(f) {
      if (!"level" %in% names(f)) {
        f$level <- NA_character_
        val_idx <- match("value", names(f))
        cols <- c(names(f)[seq_len(val_idx - 1L)], "level", "value")
        f <- f[, cols, drop = FALSE]
      }
      f
    })
  }

  out <- do.call(rbind, frames)
  rownames(out) <- NULL
  out
}

# ---- Exported user functions ----

#' Download CMIP6 climate projections for a bounding box
#'
#' Downloads CMIP6 climate projections from the Copernicus Climate Data Store
#' (`projections-cmip6`) and filters them to a geographic bounding box.
#' Accepts one or more variables, experiments, and models; because the CDS API
#' accepts a single variable, experiment, and model per request, each
#' combination is fetched and cached individually and combined into one tidy
#' data.frame.
#'
#' Requires Copernicus CDS API credentials configured via `~/.cdsapirc`,
#' `CDS_API_KEY`, or [setup_cds_credentials()].
#'
#' @param variables Character vector of CMIP6 variable names. See
#'   [list_cmip6_variables()].
#' @param experiment Character vector of CMIP6 experiment names (e.g.
#'   `"historical"`, `"ssp2_4_5"`, `"ssp5_8_5"`). See
#'   [list_cmip6_experiments()].
#' @param model Character vector of CMIP6 model names (e.g. `"cnrm_cm6_1"`,
#'   `"ipsl_cm6a_lr"`). See [list_cmip6_models()].
#' @param start_year Start year (integer, 1850-2300). Ignored when
#'   `temporal_resolution = "fixed"`.
#' @param end_year End year (integer, 1850-2300). Ignored when
#'   `temporal_resolution = "fixed"`.
#' @param north North latitude boundary (-90 to 90).
#' @param south South latitude boundary (-90 to 90).
#' @param east East longitude boundary (-180 to 180).
#' @param west West longitude boundary (-180 to 180).
#' @param temporal_resolution `"monthly"` (default), `"daily"`, or `"fixed"`.
#' @param months Integer vector of months `1:12` to retrieve (default: `1:12`).
#'   Ignored when `temporal_resolution = "fixed"`.
#' @param levels Character or numeric vector of pressure levels in hPa (e.g.
#'   `c("850", "500")`). Required for pressure-level variables (see
#'   `requires_level` in [list_cmip6_variables()]).
#' @param convert_units If `TRUE` (default), converts temperature from K to
#'   degrees C and precipitation/water fluxes from kg m-2 s-1 to mm/day.
#' @param output_dir Directory for temporary download files (default:
#'   `tempdir()`).
#' @param use_cache If `TRUE` (default), reuse cached downloads.
#' @param timeout Timeout per CDS request in seconds (default: `1800`).
#' @param retry_attempts Number of retry attempts per CDS request (default: `3`).
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A tidy data.frame with columns `year`, `month` (plus `day`, `date`
#'   for daily data; omitted for fixed data), `latitude`, `longitude`, `model`,
#'   `experiment`, `variable`, optional `level`, and `value`.
#' @export
#' @examplesIf interactive()
#' data <- cmip6_bbox(
#'   variables = "near_surface_air_temperature",
#'   experiment = "ssp2_4_5",
#'   model = "cnrm_cm6_1",
#'   start_year = 2040, end_year = 2045,
#'   north = 35, south = 8, east = 97, west = 68
#' )
cmip6_bbox <- function(variables, experiment, model,
                       start_year = NULL, end_year = NULL,
                       north, south, east, west,
                       temporal_resolution = "monthly",
                       months = 1:12,
                       levels = NULL,
                       convert_units = TRUE,
                       output_dir = tempdir(),
                       use_cache = TRUE,
                       timeout = 1800,
                       retry_attempts = 3,
                       ...) {
  parsed <- .validate_cmip6_inputs(
    variables, experiment, model, start_year, end_year,
    temporal_resolution, months, levels
  )
  if (!validate_bbox(north, south, east, west)) {
    stop("Invalid bounding box coordinates.", call. = FALSE)
  }

  area <- c(north, west, south, east)
  data <- .fetch_cmip6(
    parsed, temporal_resolution, area, convert_units,
    output_dir, use_cache, timeout, retry_attempts
  )

  data <- data[
    data$latitude >= south & data$latitude <= north &
      data$longitude >= west & data$longitude <= east, ,
    drop = FALSE
  ]
  rownames(data) <- NULL
  data
}

#' Download CMIP6 climate projections for a GeoJSON region
#'
#' Downloads CMIP6 climate projections from the Copernicus Climate Data Store
#' (`projections-cmip6`) and filters them to grid points inside a GeoJSON
#' polygon.
#'
#' @inheritParams cmip6_bbox
#' @param geojson_file Path to a GeoJSON file defining the region of interest.
#' @return A tidy data.frame with columns `year`, `month` (plus `day`, `date`
#'   for daily data; omitted for fixed data), `latitude`, `longitude`, `model`,
#'   `experiment`, `variable`, optional `level`, and `value`.
#' @export
#' @examplesIf interactive()
#' region <- system.file("extdata", "region.geojson", package = "varunayan")
#' data <- cmip6_geojson(
#'   variables = "near_surface_air_temperature",
#'   experiment = "ssp2_4_5",
#'   model = "cnrm_cm6_1",
#'   start_year = 2040, end_year = 2045,
#'   geojson_file = region
#' )
cmip6_geojson <- function(variables, experiment, model,
                          start_year = NULL, end_year = NULL,
                          geojson_file,
                          temporal_resolution = "monthly",
                          months = 1:12,
                          levels = NULL,
                          convert_units = TRUE,
                          output_dir = tempdir(),
                          use_cache = TRUE,
                          timeout = 1800,
                          retry_attempts = 3,
                          ...) {
  parsed <- .validate_cmip6_inputs(
    variables, experiment, model, start_year, end_year,
    temporal_resolution, months, levels
  )
  if (!file.exists(geojson_file)) {
    stop("GeoJSON file not found: ", geojson_file, call. = FALSE)
  }

  region_sf <- sf::st_read(geojson_file, quiet = TRUE)
  if (!is.na(sf::st_crs(region_sf))) {
    region_sf <- sf::st_transform(region_sf, 4326)
  }
  bbox <- sf::st_bbox(region_sf)
  # Pad the CDS request area by 1.5 degrees so coarse GCM boundary cells are kept
  area <- c(
    min(90, as.numeric(bbox[["ymax"]]) + 1.5),
    max(-180, as.numeric(bbox[["xmin"]]) - 1.5),
    max(-90, as.numeric(bbox[["ymin"]]) - 1.5),
    min(180, as.numeric(bbox[["xmax"]]) + 1.5)
  )

  data <- .fetch_cmip6(
    parsed, temporal_resolution, area, convert_units,
    output_dir, use_cache, timeout, retry_attempts
  )

  if (nrow(data) > 0L) {
    data <- filter_dataframe_by_geojson(data, geojson_file)
  }
  rownames(data) <- NULL
  data
}

#' Download CMIP6 climate projections for a single point
#'
#' Downloads CMIP6 climate projections from the Copernicus Climate Data Store
#' (`projections-cmip6`) and extracts the nearest GCM grid cell to a target
#' latitude and longitude using Haversine great-circle distance.
#'
#' @inheritParams cmip6_bbox
#' @param latitude Target latitude (-90 to 90).
#' @param longitude Target longitude (-180 to 180).
#' @return A tidy data.frame for the nearest grid cell per model, with columns
#'   `year`, `month` (plus `day`, `date` for daily data; omitted for fixed
#'   data), `latitude`, `longitude`, `model`, `experiment`, `variable`,
#'   optional `level`, and `value`.
#' @export
#' @examplesIf interactive()
#' data <- cmip6_point(
#'   variables = "near_surface_air_temperature",
#'   experiment = "ssp5_8_5",
#'   model = "cnrm_cm6_1",
#'   start_year = 2050, end_year = 2055,
#'   latitude = 19.076, longitude = 72.878
#' )
cmip6_point <- function(variables, experiment, model,
                        start_year = NULL, end_year = NULL,
                        latitude, longitude,
                        temporal_resolution = "monthly",
                        months = 1:12,
                        levels = NULL,
                        convert_units = TRUE,
                        output_dir = tempdir(),
                        use_cache = TRUE,
                        timeout = 1800,
                        retry_attempts = 3,
                        ...) {
  parsed <- .validate_cmip6_inputs(
    variables, experiment, model, start_year, end_year,
    temporal_resolution, months, levels
  )
  if (!validate_coordinates(latitude, longitude)) {
    stop("Invalid coordinates: latitude must be in [-90, 90] and longitude in [-180, 180].", call. = FALSE)
  }

  # Pad by 3 degrees so even the coarsest (~2.8 deg) GCM contains >= 1 grid cell
  area <- c(
    min(90, latitude + 3),
    max(-180, longitude - 3),
    max(-90, latitude - 3),
    min(180, longitude + 3)
  )

  data <- .fetch_cmip6(
    parsed, temporal_resolution, area, convert_units,
    output_dir, use_cache, timeout, retry_attempts
  )
  if (nrow(data) == 0L) {
    return(data)
  }

  # Select nearest grid cell independently per model (each GCM has its own grid)
  parts <- lapply(split(data, data$model), function(df_m) {
    pts <- unique(df_m[, c("latitude", "longitude"), drop = FALSE])
    dists <- .cmip6_haversine_km(latitude, longitude, pts$latitude, pts$longitude)
    best <- pts[which.min(dists), , drop = FALSE]
    df_m[df_m$latitude == best$latitude & df_m$longitude == best$longitude, , drop = FALSE]
  })

  out <- do.call(rbind, parts)
  rownames(out) <- NULL
  out
}
