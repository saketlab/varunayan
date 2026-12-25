#' NASA NEX-GDDP-CMIP6 Downscaled Daily Climate Projections
#'
#' Downloads and processes NASA Earth Exchange Global Daily Downscaled
#' Projections for CMIP6 (NEX-GDDP-CMIP6), daily on a 0.25-degree grid.
#'
#' Data are read anonymously (no API key required) from the AWS Open Data
#' Registry (`s3://nex-gddp-cmip6`), defaulting to the latest available file
#' version (`v2.0` where available, which fixes v1.x humidity, precipitation,
#' and temperature artifacts). Subsets are read with GDAL `/vsicurl/` byte-range
#' requests in `terra`, falling back to a full download sliced with `ncdf4`.
#'
#' @references
#' Thrasher, B., Wang, W., Michaelis, A., Melton, F., Lee, T., & Nemani, R.
#' (2022). NASA Global Daily Downscaled Projections, CMIP6. Scientific Data,
#' 9, 262. \doi{10.1038/s41597-022-01393-4}
#' @noRd

.NEXGDDP_S3_BASE <- "https://nex-gddp-cmip6.s3.us-west-2.amazonaws.com"
.NEXGDDP_S3_PREFIX <- "NEX-GDDP-CMIP6"
.NEXGDDP_NCCS_BASE <- "https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6"
.NEXGDDP_360_DAY_MODELS <- c(
  "UKESM1-0-LL", "HadGEM3-GC31-LL", "HadGEM3-GC31-MM", "KACE-1-0-G"
)
.NEXGDDP_UA <- "varunayan"

.nexgddp_is_regional_bbox <- function(north, south, east, west) {
  lat_span <- max(0, north - south)
  lon_span <- if (east >= west) (east - west) else (360 - (west - east))
  (lat_span * lon_span) < 0.25 * 180 * 360
}

.nexgddp_month_end_day <- function(year, month, model) {
  if (model %in% .NEXGDDP_360_DAY_MODELS) {
    return(30L)
  }
  year <- as.integer(year)
  month <- as.integer(month)
  if (month == 2L) {
    is_leap <- (year %% 4L == 0L && year %% 100L != 0L) || (year %% 400L == 0L)
    return(if (is_leap) 29L else 28L)
  }
  if (month %in% c(4L, 6L, 9L, 11L)) 30L else 31L
}

.nexgddp_nccs_url_from_key <- function(s3_key) {
  prefix <- paste0(.NEXGDDP_S3_PREFIX, "/")
  rel <- if (startsWith(s3_key, prefix)) {
    substring(s3_key, nchar(prefix) + 1L)
  } else {
    s3_key
  }
  paste0(.NEXGDDP_NCCS_BASE, "/", rel)
}

.nexgddp_try_nccs_ncss <- function(s3_key, variable, model, scenario,
                                   year, months,
                                   north, south, east, west,
                                   convert_units = TRUE,
                                   timeout = 60) {
  if (isTRUE(get0("ncss_down", envir = .nexgddp_s3_env, ifnotfound = FALSE))) {
    return(NULL)
  }
  ncss_url <- .nexgddp_nccs_url_from_key(s3_key)
  m_min <- min(as.integer(months))
  m_max <- max(as.integer(months))
  end_day <- .nexgddp_month_end_day(year, m_max, model)
  query <- list(
    var = variable,
    north = min(90, north + 0.25),
    south = max(-60, south - 0.25),
    west = max(-180, west - 0.25),
    east = min(180, east + 0.25),
    time_start = sprintf("%04d-%02d-01T00:00:00Z", as.integer(year), m_min),
    time_end = sprintf("%04d-%02d-%02dT23:59:59Z", as.integer(year), m_max, end_day),
    accept = "netcdf4"
  )
  req_timeout <- min(timeout, 60)

  tmp_nc <- tempfile(pattern = "nexgddp_ncss_", fileext = ".nc")
  on.exit(unlink(tmp_nc), add = TRUE)

  retried_day <- FALSE
  for (attempt in seq_len(2L)) {
    res <- tryCatch(
      {
        resp <- httr::GET(
          ncss_url,
          query = query,
          httr::user_agent(.NEXGDDP_UA),
          httr::write_disk(tmp_nc, overwrite = TRUE),
          httr::timeout(req_timeout)
        )
        list(ok = TRUE, resp = resp)
      },
      error = function(e) list(ok = FALSE, err = e)
    )
    if (!isTRUE(res$ok)) {
      if (attempt == 1L) next
      msg <- conditionMessage(res$err)
      if (grepl("timed out|timeout|could not resolve|failed to connect|connection refused",
                msg, ignore.case = TRUE)) {
        assign("ncss_down", TRUE, envir = .nexgddp_s3_env)
      }
      return(NULL)
    }
    resp <- res$resp
    status <- httr::status_code(resp)
    if (status == 400L && !retried_day) {
      txt <- tryCatch(httr::content(resp, as = "text", encoding = "UTF-8"),
                      error = function(e) "")
      if (grepl("dayOfMonth", txt, fixed = TRUE)) {
        fb_day <- if (m_max == 2L) 28L else 30L
        query$time_end <- sprintf("%04d-%02d-%02dT23:59:59Z", as.integer(year), m_max, fb_day)
        retried_day <- TRUE
        next
      }
    }
    fsize <- if (file.exists(tmp_nc)) file.info(tmp_nc)$size else 0
    if (status != 200L || fsize < 512) {
      return(NULL)
    }
    return(tryCatch(
      .nexgddp_read_local_nc(
        tmp_nc, variable, model, scenario, year, months,
        north, south, east, west, convert_units
      ),
      error = function(e) NULL
    ))
  }
  NULL
}

.NEXGDDP_FREQUENCIES <- c("daily", "monthly", "yearly")
.NEXGDDP_VERSIONS <- c("latest", "v2.0", "v1.2", "v1.1", "v1.0")
.NEXGDDP_VERSION_RANK <- c("v2.0" = 4L, "v1.2" = 3L, "v1.1" = 2L, "v1.0" = 1L)

.NEXGDDP_SCENARIO_ALIASES <- c(
  "historical" = "historical",
  "ssp126" = "ssp126",
  "ssp1_2_6" = "ssp126",
  "ssp1-2.6" = "ssp126",
  "ssp245" = "ssp245",
  "ssp2_4_5" = "ssp245",
  "ssp2-4.5" = "ssp245",
  "ssp370" = "ssp370",
  "ssp3_7_0" = "ssp370",
  "ssp3-7.0" = "ssp370",
  "ssp585" = "ssp585",
  "ssp5_8_5" = "ssp585",
  "ssp5-8.5" = "ssp585"
)

# S3 listings, per session
.nexgddp_s3_env <- new.env(parent = emptyenv())

#' Variable catalog for NASA NEX-GDDP-CMIP6 projections
#'
#' Returns the daily surface climate variables in the NASA
#' NEX-GDDP-CMIP6 archive together with native units, converted units, and
#' ERA5 equivalents.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `variable`, `description`, `raw_unit`,
#'   `unit`, and `era5_equivalent`.
#' @export
#' @examples
#' list_nexgddp_variables()
list_nexgddp_variables <- function(...) {
  data.frame(
    variable = c(
      "tas", "tasmax", "tasmin", "pr", "hurs", "huss", "sfcWind", "rsds", "rlds"
    ),
    description = c(
      "Daily near-surface air temperature (2m mean)",
      "Daily maximum near-surface air temperature (2m)",
      "Daily minimum near-surface air temperature (2m)",
      "Daily mean precipitation flux (liquid + solid)",
      "Daily near-surface relative humidity",
      "Daily near-surface specific humidity",
      "Daily mean near-surface wind speed (10m)",
      "Surface downwelling shortwave radiation",
      "Surface downwelling longwave radiation"
    ),
    raw_unit = c(
      "K", "K", "K", "kg m-2 s-1", "%", "1", "m s-1", "W m-2", "W m-2"
    ),
    unit = c(
      "degC", "degC", "degC", "mm/day", "%", "kg/kg", "m/s", "W/m^2", "W/m^2"
    ),
    era5_equivalent = c(
      "2m_temperature",
      "maximum_2m_temperature_since_previous_post_processing",
      "minimum_2m_temperature_since_previous_post_processing",
      "total_precipitation",
      "relative_humidity",
      "specific_humidity",
      "10m_wind_speed",
      "surface_solar_radiation_downwards",
      "surface_thermal_radiation_downwards"
    ),
    stringsAsFactors = FALSE
  )
}

.NEXGDDP_TEMP_VARS <- with(list_nexgddp_variables(), variable[raw_unit == "K" & unit != "K"])
.NEXGDDP_FLUX_VARS <- with(list_nexgddp_variables(), variable[raw_unit == "kg m-2 s-1" & unit == "mm/day"])

#' Scenario catalog for NASA NEX-GDDP-CMIP6 projections
#'
#' Returns the scenarios (historical and Shared Socioeconomic Pathways)
#' hosted in the AWS Open Data NASA NEX-GDDP-CMIP6 archive along with valid
#' year bounds.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `scenario`, `description`, `start_year`,
#'   `end_year`, and `cds_equivalent`.
#' @export
#' @examples
#' list_nexgddp_scenarios()
list_nexgddp_scenarios <- function(...) {
  data.frame(
    scenario = c("historical", "ssp126", "ssp245", "ssp370", "ssp585"),
    description = c(
      "Historical simulation forced by observed emissions",
      "SSP1-2.6 low emissions (2.6 W/m^2 radiative forcing by 2100)",
      "SSP2-4.5 intermediate emissions (4.5 W/m^2 by 2100)",
      "SSP3-7.0 medium-high emissions (7.0 W/m^2 by 2100)",
      "SSP5-8.5 very high emissions (8.5 W/m^2 by 2100)"
    ),
    start_year = c(1950L, 2015L, 2015L, 2015L, 2015L),
    end_year = c(2014L, 2100L, 2100L, 2100L, 2100L),
    cds_equivalent = c("historical", "ssp1_2_6", "ssp2_4_5", "ssp3_7_0", "ssp5_8_5"),
    stringsAsFactors = FALSE
  )
}

#' Model catalog for NASA NEX-GDDP-CMIP6 projections
#'
#' Returns the global climate models in the AWS Open Data NASA
#' NEX-GDDP-CMIP6 archive with ensemble member, grid label, available
#' scenarios, and any missing variables.
#'
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with columns: `model`, `ensemble`, `grid_label`,
#'   `file_model`, `scenarios`, and `missing_variables`.
#' @export
#' @examples
#' head(list_nexgddp_models())
list_nexgddp_models <- function(...) {
  all5 <- "historical,ssp126,ssp245,ssp370,ssp585"
  no370 <- "historical,ssp126,ssp245,ssp585"
  h25 <- "historical,ssp245,ssp585"
  h15 <- "historical,ssp126,ssp585"

  data.frame(
    model = c(
      "ACCESS-CM2", "ACCESS-ESM1-5", "BCC-CSM2-MR", "CESM2", "CESM2-WACCM",
      "CMCC-CM2-SR5", "CMCC-ESM2", "CNRM-CM6-1", "CNRM-ESM2-1", "CanESM5",
      "EC-Earth3", "EC-Earth3-Veg-LR", "FGOALS-g3", "GFDL-CM4", "GFDL-CM4_gr2",
      "GFDL-ESM4", "GISS-E2-1-G", "HadGEM3-GC31-LL", "HadGEM3-GC31-MM",
      "IITM-ESM", "INM-CM4-8", "INM-CM5-0", "IPSL-CM6A-LR", "KACE-1-0-G",
      "KIOST-ESM", "MIROC-ES2L", "MIROC6", "MPI-ESM1-2-HR", "MPI-ESM1-2-LR",
      "MRI-ESM2-0", "NESM3", "NorESM2-LM", "NorESM2-MM", "TaiESM1",
      "UKESM1-0-LL"
    ),
    ensemble = c(
      "r1i1p1f1", "r1i1p1f1", "r1i1p1f1", "r4i1p1f1", "r3i1p1f1",
      "r1i1p1f1", "r1i1p1f1", "r1i1p1f2", "r1i1p1f2", "r1i1p1f1",
      "r1i1p1f1", "r1i1p1f1", "r3i1p1f1", "r1i1p1f1", "r1i1p1f1",
      "r1i1p1f1", "r1i1p1f2", "r1i1p1f3", "r1i1p1f3",
      "r1i1p1f1", "r1i1p1f1", "r1i1p1f1", "r1i1p1f1", "r1i1p1f1",
      "r1i1p1f1", "r1i1p1f2", "r1i1p1f1", "r1i1p1f1", "r1i1p1f1",
      "r1i1p1f1", "r1i1p1f1", "r1i1p1f1", "r1i1p1f1", "r1i1p1f1",
      "r1i1p1f2"
    ),
    grid_label = c(
      "gn", "gn", "gn", "gn", "gn",
      "gn", "gn", "gr", "gr", "gn",
      "gr", "gr", "gn", "gr1", "gr2",
      "gr1", "gn", "gn", "gn",
      "gn", "gr1", "gr1", "gr", "gr",
      "gr1", "gn", "gn", "gn", "gn",
      "gn", "gn", "gn", "gn", "gn",
      "gn"
    ),
    file_model = c(
      "ACCESS-CM2", "ACCESS-ESM1-5", "BCC-CSM2-MR", "CESM2", "CESM2-WACCM",
      "CMCC-CM2-SR5", "CMCC-ESM2", "CNRM-CM6-1", "CNRM-ESM2-1", "CanESM5",
      "EC-Earth3", "EC-Earth3-Veg-LR", "FGOALS-g3", "GFDL-CM4", "GFDL-CM4",
      "GFDL-ESM4", "GISS-E2-1-G", "HadGEM3-GC31-LL", "HadGEM3-GC31-MM",
      "IITM-ESM", "INM-CM4-8", "INM-CM5-0", "IPSL-CM6A-LR", "KACE-1-0-G",
      "KIOST-ESM", "MIROC-ES2L", "MIROC6", "MPI-ESM1-2-HR", "MPI-ESM1-2-LR",
      "MRI-ESM2-0", "NESM3", "NorESM2-LM", "NorESM2-MM", "TaiESM1",
      "UKESM1-0-LL"
    ),
    scenarios = c(
      all5, all5, all5, all5, h25,
      all5, all5, all5, all5, all5,
      all5, all5, all5, h25, h25,
      all5, all5, no370, h15,
      all5, all5, all5, all5, all5,
      no370, all5, all5, all5, all5,
      all5, no370, all5, all5, all5,
      all5
    ),
    missing_variables = c(
      "", "", "hurs", "tasmax,tasmin", "tasmax,tasmin",
      "", "", "", "", "",
      "", "", "", "", "",
      "", "", "", "",
      "tasmax,tasmin", "", "", "huss", "",
      "", "", "", "", "",
      "", "hurs,huss", "", "", "",
      ""
    ),
    stringsAsFactors = FALSE
  )
}

.nexgddp_empty_df <- function() {
  data.frame(
    date = character(0), year = integer(0), month = integer(0), day = integer(0),
    latitude = numeric(0), longitude = numeric(0),
    model = character(0), scenario = character(0),
    variable = character(0), value = numeric(0),
    stringsAsFactors = FALSE
  )
}

.nexgddp_normalize_variables <- function(variables) {
  if (!is.character(variables) || length(variables) == 0L || anyNA(variables)) {
    stop("variables must be a non-empty character vector.", call. = FALSE)
  }
  cat_vars <- list_nexgddp_variables()$variable
  lookup <- stats::setNames(cat_vars, tolower(cat_vars))
  keys <- tolower(trimws(variables))
  bad <- !keys %in% names(lookup)
  if (any(bad)) {
    stop(
      sprintf(
        "Unknown NEX-GDDP-CMIP6 variable(s): %s. Valid variables: %s",
        paste(variables[bad], collapse = ", "),
        paste(cat_vars, collapse = ", ")
      ),
      call. = FALSE
    )
  }
  unique(unname(lookup[keys]))
}

.nexgddp_normalize_scenarios <- function(scenario) {
  if (!is.character(scenario) || length(scenario) == 0L || anyNA(scenario)) {
    stop("scenario must be a non-empty character vector.", call. = FALSE)
  }
  keys <- tolower(trimws(scenario))
  bad <- !keys %in% names(.NEXGDDP_SCENARIO_ALIASES)
  if (any(bad)) {
    stop(
      sprintf(
        "Unknown NEX-GDDP-CMIP6 scenario(s): %s. Valid scenarios: %s",
        paste(scenario[bad], collapse = ", "),
        paste(list_nexgddp_scenarios()$scenario, collapse = ", ")
      ),
      call. = FALSE
    )
  }
  unique(unname(.NEXGDDP_SCENARIO_ALIASES[keys]))
}

.nexgddp_normalize_models <- function(model) {
  if (!is.character(model) || length(model) == 0L || anyNA(model)) {
    stop("model must be a non-empty character vector.", call. = FALSE)
  }
  cat_models <- list_nexgddp_models()$model
  lookup <- stats::setNames(cat_models, tolower(cat_models))
  keys <- tolower(trimws(model))
  bad <- !keys %in% names(lookup)
  if (any(bad)) {
    stop(
      sprintf(
        "Unknown NEX-GDDP-CMIP6 model(s): %s. Use list_nexgddp_models() to see all 35 models.",
        paste(model[bad], collapse = ", ")
      ),
      call. = FALSE
    )
  }
  unique(unname(lookup[keys]))
}

.validate_nexgddp_inputs <- function(variables, scenario, model,
                                     start_year, end_year,
                                     months = 1:12,
                                     frequency = "daily",
                                     version = "latest",
                                     accumulation = "total") {
  .check_accumulation(accumulation)
  vars <- .nexgddp_normalize_variables(variables)
  scens <- .nexgddp_normalize_scenarios(scenario)
  mdls <- .nexgddp_normalize_models(model)

  if (!is.numeric(start_year) || !is.numeric(end_year) ||
    length(start_year) != 1L || length(end_year) != 1L ||
    is.na(start_year) || is.na(end_year)) {
    stop("start_year and end_year must be single integers.", call. = FALSE)
  }
  sy <- as.integer(start_year)
  ey <- as.integer(end_year)
  if (sy > ey) {
    stop(sprintf("start_year (%d) must be <= end_year (%d).", sy, ey), call. = FALSE)
  }

  if (!is.character(frequency) || length(frequency) != 1L || !frequency %in% .NEXGDDP_FREQUENCIES) {
    stop(
      sprintf("frequency must be one of: %s", paste(.NEXGDDP_FREQUENCIES, collapse = ", ")),
      call. = FALSE
    )
  }
  if (!is.character(version) || length(version) != 1L || !version %in% .NEXGDDP_VERSIONS) {
    stop(
      sprintf("version must be one of: %s", paste(.NEXGDDP_VERSIONS, collapse = ", ")),
      call. = FALSE
    )
  }

  months_clean <- .clean_months(months)

  scen_tbl <- list_nexgddp_scenarios()
  for (s in scens) {
    row <- scen_tbl[scen_tbl$scenario == s, , drop = FALSE]
    if (sy < row$start_year || ey > row$end_year) {
      stop(
        sprintf(
          "Years %d-%d outside valid range %d-%d for scenario '%s'.",
          sy, ey, row$start_year, row$end_year, s
        ),
        call. = FALSE
      )
    }
  }

  mdl_tbl <- list_nexgddp_models()
  for (m in mdls) {
    row <- mdl_tbl[mdl_tbl$model == m, , drop = FALSE]
    avail_s <- strsplit(row$scenarios, ",", fixed = TRUE)[[1]]
    miss_v <- if (nzchar(row$missing_variables)) {
      strsplit(row$missing_variables, ",", fixed = TRUE)[[1]]
    } else {
      character(0)
    }
    for (s in scens) {
      if (!s %in% avail_s) {
        stop(
          sprintf(
            "Scenario '%s' is not available for model '%s'. Available: %s",
            s, m, paste(avail_s, collapse = ", ")
          ),
          call. = FALSE
        )
      }
    }
    for (v in vars) {
      if (v %in% miss_v) {
        stop(
          sprintf(
            "Variable '%s' is not available for model '%s' (missing: %s).",
            v, m, paste(miss_v, collapse = ", ")
          ),
          call. = FALSE
        )
      }
    }
  }

  list(
    variables = vars,
    scenarios = scens,
    models = mdls,
    years = seq.int(sy, ey),
    months = months_clean,
    frequency = frequency,
    version = version,
    accumulation = accumulation
  )
}

# dates of a full year, for a file without a readable time axis
.nexgddp_calendar_dates <- function(year, n_days) {
  cal <- switch(as.character(n_days),
    "360" = "360_day",
    "365" = "noleap",
    "366" = "all_leap",
    stop(sprintf("Cannot date the %d days of %d without a time axis.", n_days, year), call. = FALSE)
  )
  .parse_cf_time(seq_len(n_days) - 1, sprintf("days since %04d-01-01", as.integer(year)), cal)
}

.nexgddp_terra_dates <- function(times, year) {
  d <- as.Date(times)
  # terra garbles 360-day calendars: their dates repeat or go backwards
  if (anyNA(d) || any(diff(d) <= 0)) {
    return(.nexgddp_calendar_dates(year, length(d)))
  }
  .parse_cf_time(as.numeric(d), "days since 1970-01-01", "proleptic_gregorian")
}

.nexgddp_nc_dates <- function(nc, year) {
  time <- nc$dim$time
  cal <- ncdf4::ncatt_get(nc, "time", "calendar")
  tryCatch(
    .parse_cf_time(time$vals, time$units, if (cal$hasatt) cal$value else "standard"),
    error = function(e) .nexgddp_calendar_dates(year, time$len)
  )
}

.nexgddp_convert_values <- function(vals, variable, convert_units = TRUE) {
  if (!isTRUE(convert_units)) {
    return(vals)
  }
  if (variable %in% .NEXGDDP_TEMP_VARS) {
    return(vals - 273.15)
  }
  if (variable %in% .NEXGDDP_FLUX_VARS) {
    return(vals * 86400)
  }
  vals
}

.nexgddp_list_s3_keys <- function(model, scenario, variable, timeout = 30) {
  cache_id <- paste(model, scenario, variable, sep = "/")
  if (exists(cache_id, envir = .nexgddp_s3_env, inherits = FALSE)) {
    return(get(cache_id, envir = .nexgddp_s3_env, inherits = FALSE))
  }

  mdl_tbl <- list_nexgddp_models()
  ens <- mdl_tbl$ensemble[mdl_tbl$model == model][1]
  prefix <- sprintf("%s/%s/%s/%s/%s/", .NEXGDDP_S3_PREFIX, model, scenario, ens, variable)

  keys <- character(0)
  cont_token <- NULL
  repeat {
    qry <- list("list-type" = "2", prefix = prefix)
    if (!is.null(cont_token)) {
      qry[["continuation-token"]] <- cont_token
    }
    resp <- httr::GET(
      paste0(.NEXGDDP_S3_BASE, "/"),
      query = qry,
      httr::user_agent(.NEXGDDP_UA),
      httr::timeout(timeout)
    )
    httr::stop_for_status(resp)
    txt <- httr::content(resp, as = "text", encoding = "UTF-8")

    matches <- regmatches(txt, gregexpr("<Key>([^<]+)</Key>", txt, perl = TRUE))[[1]]
    if (length(matches) > 0L) {
      keys <- c(keys, sub("^<Key>(.*)</Key>$", "\\1", matches, perl = TRUE))
    }

    if (grepl("<IsTruncated>true</IsTruncated>", txt, fixed = TRUE)) {
      tok_m <- regmatches(
        txt, regexpr("<NextContinuationToken>([^<]+)</NextContinuationToken>", txt, perl = TRUE)
      )
      if (length(tok_m) == 0L || !nzchar(tok_m)) break
      cont_token <- sub("^<NextContinuationToken>(.*)</NextContinuationToken>$", "\\1", tok_m, perl = TRUE)
    } else {
      break
    }
  }

  nc_keys <- keys[grepl("\\.nc$", keys)]
  year_map <- list()
  for (k in nc_keys) {
    m <- regexec("_([0-9]{4})(?:_(v[0-9]+\\.[0-9]+))?\\.nc$", k, perl = TRUE)
    parts <- regmatches(k, m)[[1]]
    if (length(parts) >= 2L) {
      yr_str <- parts[2]
      ver <- if (length(parts) >= 3L && nzchar(parts[3])) parts[3] else "v1.0"
      if (is.null(year_map[[yr_str]])) {
        year_map[[yr_str]] <- list()
      }
      year_map[[yr_str]][[ver]] <- k
    }
  }

  assign(cache_id, year_map, envir = .nexgddp_s3_env)
  year_map
}

.nexgddp_resolve_s3_key <- function(model, scenario, variable, year,
                                    version = "latest", timeout = 30) {
  year_map <- .nexgddp_list_s3_keys(model, scenario, variable, timeout = timeout)
  yr_str <- as.character(as.integer(year))
  avail <- year_map[[yr_str]]
  if (is.null(avail) || length(avail) == 0L) {
    stop(
      sprintf(
        "No NEX-GDDP-CMIP6 file found on AWS S3 for %s/%s/%s in year %d.",
        model, scenario, variable, year
      ),
      call. = FALSE
    )
  }

  if (version == "latest") {
    vers <- names(avail)
    ranks <- .NEXGDDP_VERSION_RANK[vers]
    ranks[is.na(ranks)] <- 0L
    best_ver <- vers[which.max(ranks)]
    return(list(key = avail[[best_ver]], version = best_ver))
  }

  if (is.null(avail[[version]])) {
    stop(
      sprintf(
        "Version '%s' not found for %s/%s/%s (%d). Available: %s",
        version, model, scenario, variable, year,
        paste(sort(names(avail)), collapse = ", ")
      ),
      call. = FALSE
    )
  }
  list(key = avail[[version]], version = version)
}

.nexgddp_lon_intervals_360 <- function(west, east) {
  if (west >= 0) {
    list(c(west, east))
  } else if (east <= 0) {
    list(c(west + 360, east + 360))
  } else {
    list(c(west + 360, 360), c(0, east))
  }
}

# lat, lon and t give the cell of each value in flat
.nexgddp_tidy <- function(flat, lat, lon, t, cal, model, scenario, variable, convert_units) {
  flat[abs(flat) > 1e15] <- NA_real_
  flat <- .nexgddp_convert_values(flat, variable, convert_units)
  ok <- !is.na(flat)
  if (!any(ok)) {
    return(NULL)
  }
  t <- t[ok]
  data.frame(
    date = cal$date[t],
    year = cal$year[t],
    month = cal$month[t],
    day = cal$day[t],
    latitude = round(lat[ok], 4),
    longitude = round(lon[ok], 4),
    model = model,
    scenario = scenario,
    variable = variable,
    value = flat[ok],
    stringsAsFactors = FALSE
  )
}

.nexgddp_bind <- function(frames) {
  frames <- Filter(function(f) !is.null(f) && nrow(f) > 0L, frames)
  if (length(frames)) as.data.frame(data.table::rbindlist(frames)) else .nexgddp_empty_df()
}

.nexgddp_read_terra_vsicurl <- function(s3_url, variable, model, scenario,
                                        year, months,
                                        north, south, east, west,
                                        convert_units = TRUE) {
  dsn <- sprintf('NETCDF:"/vsicurl/%s":%s', s3_url, variable)
  r <- terra::rast(dsn)
  cal <- .nexgddp_terra_dates(terra::time(r), year)
  t_idx <- which(cal$month %in% months)
  if (length(t_idx) == 0L) {
    return(.nexgddp_empty_df())
  }

  r_sub <- r[[t_idx]]
  intervals <- .nexgddp_lon_intervals_360(west, east)
  frames <- list()

  for (iv in intervals) {
    # keeps boundary centres at .125/.375/.625/.875
    ex <- terra::ext(
      max(0, iv[1] - 0.13),
      min(360, iv[2] + 0.13),
      max(-60, south - 0.13),
      min(90, north + 0.13)
    )
    cropped <- tryCatch(
      terra::crop(r_sub, ex),
      error = function(e) NULL
    )
    if (is.null(cropped) || terra::ncell(cropped) == 0L) next

    xy <- terra::xyFromCell(cropped, seq_len(terra::ncell(cropped)))
    lons <- ifelse(xy[, 1] > 180, xy[, 1] - 360, xy[, 1])
    lats <- xy[, 2]
    in_box <- (lats >= south & lats <= north & lons >= west & lons <= east)
    if (!any(in_box)) next

    vals_mat <- terra::values(cropped, mat = TRUE)
    vals_mat <- vals_mat[in_box, , drop = FALSE]
    n_cells <- nrow(vals_mat)
    n_t <- ncol(vals_mat)
    frames[[length(frames) + 1L]] <- .nexgddp_tidy(
      as.numeric(vals_mat),
      lat = rep(lats[in_box], times = n_t),
      lon = rep(lons[in_box], times = n_t),
      t = rep(t_idx, each = n_cells),
      cal, model, scenario, variable, convert_units
    )
  }

  .nexgddp_bind(frames)
}

.nexgddp_read_local_nc <- function(nc_file, variable, model, scenario,
                                   year, months,
                                   north, south, east, west,
                                   convert_units = TRUE) {
  nc <- ncdf4::nc_open(nc_file)
  on.exit(ncdf4::nc_close(nc), add = TRUE)

  lats <- as.numeric(ncdf4::ncvar_get(nc, "lat"))
  lons_raw <- as.numeric(ncdf4::ncvar_get(nc, "lon"))
  lons_norm <- ifelse(lons_raw > 180, ((lons_raw + 180) %% 360) - 180, lons_raw)

  lat_idx <- which(lats >= south & lats <= north)
  lon_idx <- which(lons_norm >= west & lons_norm <= east)
  if (length(lat_idx) == 0L || length(lon_idx) == 0L) {
    return(.nexgddp_empty_df())
  }

  cal <- .nexgddp_nc_dates(nc, year)
  t_idx <- which(cal$month %in% months)
  if (length(t_idx) == 0L) {
    return(.nexgddp_empty_df())
  }

  # contiguous lon runs; splits at the prime meridian
  gaps <- which(diff(lon_idx) > 1L)
  starts <- c(1L, gaps + 1L)
  ends <- c(gaps, length(lon_idx))

  t_start <- min(t_idx)
  t_count <- max(t_idx) - t_start + 1L
  t_rel <- t_idx - t_start + 1L

  frames <- list()
  for (r_i in seq_along(starts)) {
    sub_lon_idx <- lon_idx[starts[r_i]:ends[r_i]]
    raw <- ncdf4::ncvar_get(
      nc, variable,
      start = c(min(sub_lon_idx), min(lat_idx), t_start),
      count = c(length(sub_lon_idx), length(lat_idx), t_count),
      collapse_degen = FALSE
    )
    raw <- raw[, , t_rel, drop = FALSE]
    n_lo <- length(sub_lon_idx)
    n_la <- length(lat_idx)
    n_t <- length(t_idx)
    frames[[length(frames) + 1L]] <- .nexgddp_tidy(
      as.numeric(raw),
      lat = rep(rep(lats[lat_idx], each = n_lo), times = n_t),
      lon = rep(lons_norm[sub_lon_idx], times = n_la * n_t),
      t = rep(t_idx, each = n_lo * n_la),
      cal, model, scenario, variable, convert_units
    )
  }

  .nexgddp_bind(frames)
}

.nexgddp_fetch_single_year <- function(model, scenario, variable, year, months,
                                       north, south, east, west,
                                       version = "latest",
                                       convert_units = TRUE,
                                       use_cache = TRUE,
                                       timeout = 300,
                                       retry_attempts = 3) {
  cache_key <- .source_cache_key(list(
    source = "nexgddp",
    model = model,
    scenario = scenario,
    variable = variable,
    year = as.integer(year),
    months = as.integer(months),
    bbox = round(c(north, south, east, west), 4),
    version = version,
    convert_units = isTRUE(convert_units)
  ))

  cached <- if (isTRUE(use_cache)) .load_cached_frame(cache_key)
  if (!is.null(cached)) {
    message(sprintf("Loading NEX-GDDP-CMIP6 %s (%s/%s/%d) from cache", variable, model, scenario, year))
    return(cached)
  }

  resolved <- .nexgddp_resolve_s3_key(
    model, scenario, variable, year,
    version = version, timeout = min(timeout, 30)
  )
  s3_url <- paste0(.NEXGDDP_S3_BASE, "/", resolved$key)
  message(sprintf(
    "Fetching NEX-GDDP-CMIP6 %s | %s | %s | %d (%s)",
    variable, model, scenario, year, resolved$version
  ))

  df <- NULL
  # Server-side NCSS cropping is ~24x faster than pulling global daily chunks over S3.
  if (.nexgddp_is_regional_bbox(north, south, east, west)) {
    df <- tryCatch(
      .nexgddp_try_nccs_ncss(
        s3_key = resolved$key,
        variable = variable,
        model = model,
        scenario = scenario,
        year = year,
        months = months,
        north = north,
        south = south,
        east = east,
        west = west,
        convert_units = convert_units,
        timeout = timeout
      ),
      error = function(e) NULL
    )
  }

  # Serial /vsicurl/ range reads only pay off for very short windows (<= 2 months).
  if (.nexgddp_incomplete(df, months) && length(months) <= 2L) {
    for (attempt in seq_len(retry_attempts)) {
      df <- tryCatch(
        .nexgddp_read_terra_vsicurl(
          s3_url, variable, model, scenario, year, months,
          north, south, east, west, convert_units
        ),
        error = function(e) {
          if (attempt < retry_attempts) Sys.sleep(1.5 * attempt)
          NULL
        }
      )
      if (!.nexgddp_incomplete(df, months)) break
    }
  }

  if (.nexgddp_incomplete(df, months)) {
    tmp_nc <- tempfile(pattern = "nexgddp_", fileext = ".nc")
    on.exit(unlink(tmp_nc), add = TRUE)
    last_err <- NULL
    for (attempt in seq_len(retry_attempts)) {
      ok <- tryCatch(
        {
          resp <- httr::GET(
            s3_url,
            httr::user_agent(.NEXGDDP_UA),
            httr::write_disk(tmp_nc, overwrite = TRUE),
            httr::timeout(timeout)
          )
          httr::stop_for_status(resp)
          TRUE
        },
        error = function(e) {
          last_err <<- e
          if (attempt < retry_attempts) Sys.sleep(2 * attempt)
          FALSE
        }
      )
      if (isTRUE(ok)) break
    }
    if (!file.exists(tmp_nc) || file.info(tmp_nc)$size == 0) {
      msg <- if (!is.null(last_err)) conditionMessage(last_err) else "unknown error"
      stop(
        sprintf(
          "NEX-GDDP-CMIP6 download failed for %s (%s/%s/%d): %s",
          variable, model, scenario, year, msg
        ),
        call. = FALSE
      )
    }
    df <- .nexgddp_read_local_nc(
      tmp_nc, variable, model, scenario, year, months,
      north, south, east, west, convert_units
    )
  }

  if (.nexgddp_incomplete(df, months)) {
    warning(sprintf(
      "NEX-GDDP-CMIP6 %s (%s/%s/%d) has %d days; it is not cached.",
      variable, model, scenario, year, length(unique(df$date))
    ), call. = FALSE)
  } else if (isTRUE(use_cache)) {
    .save_cached_frame(cache_key, df)
  }

  df
}

# NULL, or fewer than 28 dates a month: a failed or truncated read
.nexgddp_incomplete <- function(df, months) {
  is.null(df) || length(unique(df$date)) < 28L * length(unique(months))
}

.nexgddp_group_cols <- function(frequency) {
  c("year", if (frequency == "monthly") "month", "latitude", "longitude", "model", "scenario", "variable")
}

# raw pr is a rate, so never summed; sorted as in Python
.nexgddp_aggregate_frequency <- function(df, frequency, accumulation = "total",
                                         convert_units = TRUE) {
  if (nrow(df) == 0L || frequency == "daily") {
    return(df)
  }
  by <- .nexgddp_group_cols(frequency)
  sum_vars <- if (accumulation == "total" && isTRUE(convert_units)) .NEXGDDP_FLUX_VARS else character()
  dt <- data.table::as.data.table(df)
  agg <- dt[, list(value = if (all(is.na(value))) {
    NA_real_
  } else if (.BY$variable %in% sum_vars) {
    sum(value, na.rm = TRUE)
  } else {
    mean(value, na.rm = TRUE)
  }), keyby = by]
  as.data.frame(agg)
}

.fetch_nexgddp <- function(parsed, north, south, east, west,
                           convert_units = TRUE, use_cache = TRUE,
                           timeout = 300, retry_attempts = 3) {
  combos <- expand.grid(
    year = parsed$years,
    variable = parsed$variables,
    scenario = parsed$scenarios,
    model = parsed$models,
    stringsAsFactors = FALSE
  )
  frames <- lapply(seq_len(nrow(combos)), function(i) {
    df <- .nexgddp_fetch_single_year(
      model = combos$model[i],
      scenario = combos$scenario[i],
      variable = combos$variable[i],
      year = combos$year[i],
      months = parsed$months,
      north = north,
      south = south,
      east = east,
      west = west,
      version = parsed$version,
      convert_units = convert_units,
      use_cache = use_cache,
      timeout = timeout,
      retry_attempts = retry_attempts
    )
    # a file holds one year, so no period spans two files
    .nexgddp_aggregate_frequency(df, parsed$frequency, parsed$accumulation, convert_units)
  })
  out <- .nexgddp_bind(frames)
  if (parsed$frequency != "daily") data.table::setorderv(out, intersect(.nexgddp_group_cols(parsed$frequency), names(out)))
  out
}

#' Download NASA NEX-GDDP-CMIP6 projections for a bounding box
#'
#' Downloads bias-corrected, downscaled 0.25-degree daily CMIP6 climate
#' projections from the AWS Open Data NASA NEX-GDDP-CMIP6 archive (no API key
#' required) and filters them to a geographic bounding box.
#'
#' NEX-GDDP-CMIP6 grid centers sit at half-step offsets
#' (`0.125, 0.375, 0.625, 0.875` degrees), shifted by 0.125 degrees relative
#' to ERA5 and IMD 0.25-degree rainfall (`0.00, 0.25, 0.50, 0.75`), and are
#' bias-corrected against GMFD (Sheffield et al. 2006).
#'
#' @param variables Character vector of variable names (e.g. `"tas"`,
#'   `"tasmax"`, `"hurs"`, `"pr"`). See [list_nexgddp_variables()].
#' @param scenario Character vector of scenario names (`"historical"`,
#'   `"ssp126"`, `"ssp245"`, `"ssp370"`, `"ssp585"`; CDS-style aliases such as
#'   `"ssp2_4_5"` are also accepted). See [list_nexgddp_scenarios()].
#' @param model Character vector of GCM names (e.g. `"ACCESS-CM2"`,
#'   `"IITM-ESM"`). See [list_nexgddp_models()].
#' @param start_year Start year (1950-2014 for `"historical"`; 2015-2100 for
#'   SSP scenarios).
#' @param end_year End year.
#' @param north North latitude boundary (-90 to 90).
#' @param south South latitude boundary (-90 to 90).
#' @param east East longitude boundary (-180 to 180).
#' @param west West longitude boundary (-180 to 180).
#' @param months Integer vector of calendar months `1:12` to retrieve
#'   (default: `1:12`).
#' @param frequency Temporal aggregation: `"daily"` (default), `"monthly"`, or
#'   `"yearly"`.
#' @param accumulation For monthly or yearly `pr`: `"total"` (default, mm per
#'   period) or `"daily_mean"` (mm/day). Other variables are averaged.
#' @param version Dataset version to resolve: `"latest"` (default, selects
#'   `v2.0` where available), `"v2.0"`, `"v1.2"`, `"v1.1"`, or `"v1.0"`.
#' @param convert_units If `TRUE` (default), converts `tas`/`tasmax`/`tasmin`
#'   from K to degrees C and `pr` from kg m-2 s-1 to mm/day.
#' @param use_cache If `TRUE` (default), cache and reuse processed annual
#'   subsets.
#' @param timeout HTTP timeout in seconds (default: `300`).
#' @param retry_attempts Number of retry attempts per file (default: `3`).
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A tidy data.frame with columns `date`, `year`, `month`, `day`
#'   (for `frequency = "daily"`), `latitude`, `longitude`, `model`,
#'   `scenario`, `variable`, and `value`.
#' @export
#' @examplesIf interactive()
#' data <- nexgddp_bbox(
#'   variables = c("tas", "hurs"),
#'   scenario = "ssp245",
#'   model = "ACCESS-CM2",
#'   start_year = 2050, end_year = 2050,
#'   north = 20, south = 18, east = 74, west = 72,
#'   months = 5
#' )
nexgddp_bbox <- function(variables, scenario, model,
                         start_year, end_year,
                         north, south, east, west,
                         months = 1:12,
                         frequency = "daily",
                         accumulation = "total",
                         version = "latest",
                         convert_units = TRUE,
                         use_cache = TRUE,
                         timeout = 300,
                         retry_attempts = 3,
                         ...) {
  parsed <- .validate_nexgddp_inputs(
    variables, scenario, model, start_year, end_year,
    months = months, frequency = frequency, version = version,
    accumulation = accumulation
  )
  if (!validate_bbox(north, south, east, west)) {
    stop("Invalid bounding box coordinates.", call. = FALSE)
  }

  data <- .fetch_nexgddp(
    parsed,
    north = north, south = south, east = east, west = west,
    convert_units = convert_units, use_cache = use_cache,
    timeout = timeout, retry_attempts = retry_attempts
  )
  if (nrow(data) == 0L) {
    return(data)
  }
  data <- .filter_bbox(data, north, south, east, west)
  rownames(data) <- NULL
  data
}

#' Download NASA NEX-GDDP-CMIP6 projections for a GeoJSON region
#'
#' Downloads 0.25-degree NASA NEX-GDDP-CMIP6 projections from AWS Open Data
#' and filters grid points to those inside a GeoJSON polygon.
#'
#' @inheritParams nexgddp_bbox
#' @param geojson_file Path to a GeoJSON file defining the region of interest.
#' @return A tidy data.frame filtered to grid cells inside `geojson_file`.
#' @export
#' @examplesIf interactive()
#' region <- system.file("extdata", "region.geojson", package = "varunayan")
#' data <- nexgddp_geojson(
#'   variables = "tas",
#'   scenario = "ssp245",
#'   model = "ACCESS-CM2",
#'   start_year = 2050, end_year = 2050,
#'   geojson_file = region,
#'   months = 5
#' )
nexgddp_geojson <- function(variables, scenario, model,
                            start_year, end_year,
                            geojson_file,
                            months = 1:12,
                            frequency = "daily",
                            accumulation = "total",
                            version = "latest",
                            convert_units = TRUE,
                            use_cache = TRUE,
                            timeout = 300,
                            retry_attempts = 3,
                            ...) {
  parsed <- .validate_nexgddp_inputs(
    variables, scenario, model, start_year, end_year,
    months = months, frequency = frequency, version = version,
    accumulation = accumulation
  )
  region_sf <- .read_region(geojson_file)
  bb <- sf::st_bbox(region_sf)
  north <- min(90, as.numeric(bb[["ymax"]]) + 0.3)
  south <- max(-90, as.numeric(bb[["ymin"]]) - 0.3)
  east <- min(180, as.numeric(bb[["xmax"]]) + 0.3)
  west <- max(-180, as.numeric(bb[["xmin"]]) - 0.3)

  data <- .fetch_nexgddp(
    parsed,
    north = north, south = south, east = east, west = west,
    convert_units = convert_units, use_cache = use_cache,
    timeout = timeout, retry_attempts = retry_attempts
  )
  if (nrow(data) > 0L) {
    data <- filter_dataframe_by_geojson(data, region_sf)
  }
  rownames(data) <- NULL
  data
}

#' Download NASA NEX-GDDP-CMIP6 projections for a single point
#'
#' Downloads 0.25-degree NASA NEX-GDDP-CMIP6 projections from AWS Open Data
#' and extracts the nearest land grid cell using Haversine great-circle
#' distance.
#'
#' @inheritParams nexgddp_bbox
#' @param latitude Target latitude (-90 to 90).
#' @param longitude Target longitude (-180 to 180).
#' @return A tidy data.frame for the nearest 0.25-degree grid cell.
#' @export
#' @examplesIf interactive()
#' data <- nexgddp_point(
#'   variables = c("tas", "hurs"),
#'   scenario = "ssp585",
#'   model = "ACCESS-CM2",
#'   start_year = 2050, end_year = 2050,
#'   latitude = 19.076, longitude = 72.878,
#'   months = 5
#' )
nexgddp_point <- function(variables, scenario, model,
                          start_year, end_year,
                          latitude, longitude,
                          months = 1:12,
                          frequency = "daily",
                          accumulation = "total",
                          version = "latest",
                          convert_units = TRUE,
                          use_cache = TRUE,
                          timeout = 300,
                          retry_attempts = 3,
                          ...) {
  parsed <- .validate_nexgddp_inputs(
    variables, scenario, model, start_year, end_year,
    months = months, frequency = frequency, version = version,
    accumulation = accumulation
  )
  if (!validate_coordinates(latitude, longitude)) {
    stop("Invalid coordinates: latitude must be in [-90, 90] and longitude in [-180, 180].", call. = FALSE)
  }

  north <- min(90, latitude + 0.5)
  south <- max(-90, latitude - 0.5)
  east <- min(180, longitude + 0.5)
  west <- max(-180, longitude - 0.5)

  data <- .fetch_nexgddp(
    parsed,
    north = north, south = south, east = east, west = west,
    convert_units = convert_units, use_cache = use_cache,
    timeout = timeout, retry_attempts = retry_attempts
  )
  if (nrow(data) == 0L) {
    return(data)
  }

  out <- .nearest_by_km(data, latitude, longitude)
  rownames(out) <- NULL
  out
}

#' Compute heat-stress indices from NASA NEX-GDDP-CMIP6 projections
#'
#' Computes daily wet-bulb temperature (Stull 2011), NWS heat index, simple
#' WBGT, Humidex, and (when `sfcWind` is available) UTCI from daily-mean
#' near-surface air temperature (`tas`) and relative humidity (`hurs`), with
#' optional shortwave solar load (`rsds`) for mean radiant temperature.
#'
#' Pass either a tidy data.frame returned by [nexgddp_bbox()],
#' [nexgddp_geojson()], or [nexgddp_point()] via `data`, or provide
#' `scenario`, `model`, `start_year`, `end_year`, and a region to fetch the
#' required variables automatically.
#'
#' Pairs daily-mean `tas` with daily-mean `hurs`; `tasmax` with daily-mean
#' `hurs` overstates the afternoon wet-bulb temperature. The v1.0 files have
#' humidity artifacts.
#'
#' @param data Optional tidy data.frame from `nexgddp_*` containing at least
#'   `tas` and `hurs` (in degrees C and percent).
#' @param scenario Scenario name(s) if fetching directly.
#' @param model Model name(s) if fetching directly.
#' @param start_year Start year if fetching directly.
#' @param end_year End year if fetching directly.
#' @param north,south,east,west Bounding box coordinates if fetching directly.
#' @param geojson_file Path to GeoJSON polygon if fetching directly.
#' @param latitude,longitude Point coordinates if fetching directly.
#' @param months Integer vector of months `1:12` (default: `1:12`).
#' @param solar_load If `TRUE`, include `rsds` in mean radiant temperature for
#'   UTCI (default: `FALSE`).
#' @param version Dataset version (default: `"latest"`).
#' @param use_cache If `TRUE` (default), use cache.
#' @param timeout HTTP timeout in seconds (default: `300`).
#' @param retry_attempts Number of retry attempts (default: `3`).
#' @param ... Arguments forwarded by PascalCase aliases.
#' @return A data.frame with daily heat-stress indices (`temp_c`, `rh`,
#'   `dewpoint_c`, `wet_bulb`, `heat_index`, `wbgt`, `humidex`, optional
#'   `wind_speed`, `solar_radiation`, `utci`, `utci_stress`, plus `wbgt_risk`
#'   and `heat_index_risk`).
#' @export
#' @examplesIf interactive()
#' hs <- nexgddp_heat_stress(
#'   scenario = "ssp245",
#'   model = "ACCESS-CM2",
#'   start_year = 2050, end_year = 2050,
#'   latitude = 19.076, longitude = 72.878,
#'   months = 5
#' )
nexgddp_heat_stress <- function(data = NULL,
                                scenario = NULL,
                                model = NULL,
                                start_year = NULL,
                                end_year = NULL,
                                north = NULL, south = NULL,
                                east = NULL, west = NULL,
                                geojson_file = NULL,
                                latitude = NULL, longitude = NULL,
                                months = 1:12,
                                solar_load = FALSE,
                                version = "latest",
                                use_cache = TRUE,
                                timeout = 300,
                                retry_attempts = 3,
                                ...) {
  if (is.null(data)) {
    if (is.null(scenario) || is.null(model) || is.null(start_year) || is.null(end_year)) {
      stop("Provide either `data` or (`scenario`, `model`, `start_year`, `end_year`).", call. = FALSE)
    }
    req_vars <- c("tas", "hurs", "sfcWind", if (isTRUE(solar_load)) "rsds")
    if (!is.null(geojson_file)) {
      data <- nexgddp_geojson(
        variables = req_vars, scenario = scenario, model = model,
        start_year = start_year, end_year = end_year,
        geojson_file = geojson_file, months = months, frequency = "daily",
        version = version, convert_units = TRUE, use_cache = use_cache,
        timeout = timeout, retry_attempts = retry_attempts
      )
    } else if (!is.null(latitude) && !is.null(longitude)) {
      data <- nexgddp_point(
        variables = req_vars, scenario = scenario, model = model,
        start_year = start_year, end_year = end_year,
        latitude = latitude, longitude = longitude, months = months,
        frequency = "daily", version = version, convert_units = TRUE,
        use_cache = use_cache, timeout = timeout, retry_attempts = retry_attempts
      )
    } else if (!is.null(north) && !is.null(south) && !is.null(east) && !is.null(west)) {
      data <- nexgddp_bbox(
        variables = req_vars, scenario = scenario, model = model,
        start_year = start_year, end_year = end_year,
        north = north, south = south, east = east, west = west,
        months = months, frequency = "daily", version = version,
        convert_units = TRUE, use_cache = use_cache,
        timeout = timeout, retry_attempts = retry_attempts
      )
    } else {
      stop("Specify a region via `geojson_file`, (`north`, `south`, `east`, `west`), or (`latitude`, `longitude`).", call. = FALSE)
    }
  }

  if (nrow(data) == 0L) {
    return(data.frame())
  }

  req_cols <- c("variable", "value", "latitude", "longitude")
  miss_cols <- setdiff(req_cols, names(data))
  if (length(miss_cols) > 0L) {
    stop("Input data is missing required columns: ", paste(miss_cols, collapse = ", "), call. = FALSE)
  }

  present_vars <- unique(data$variable)
  if (!all(c("tas", "hurs") %in% present_vars)) {
    stop(
      sprintf(
        "nexgddp_heat_stress requires at least 'tas' and 'hurs'; found: %s",
        paste(present_vars, collapse = ", ")
      ),
      call. = FALSE
    )
  }

  id_cols <- intersect(
    c("date", "year", "month", "day", "latitude", "longitude", "model", "scenario"),
    names(data)
  )
  key_str <- do.call(paste, c(data[id_cols], sep = "\r"))
  uniq_idx <- !duplicated(key_str)
  out <- data[uniq_idx, id_cols, drop = FALSE]
  rownames(out) <- NULL
  out_keys <- key_str[uniq_idx]

  extract_var <- function(vname) {
    sub <- data[data$variable == vname, , drop = FALSE]
    if (nrow(sub) == 0L) {
      return(NULL)
    }
    sub_keys <- do.call(paste, c(sub[id_cols], sep = "\r"))
    m <- match(out_keys, sub_keys)
    as.numeric(sub$value[m])
  }

  temp_c <- extract_var("tas")
  if (stats::median(temp_c, na.rm = TRUE) > 150) {
    stop("tas values appear to be in Kelvin (> 150); fetch with convert_units = TRUE.", call. = FALSE)
  }
  rh <- pmin(pmax(extract_var("hurs"), 1e-6), 100)
  dewpoint_c <- dewpoint_from_relative_humidity(temp_c, rh)

  out$temp_c <- temp_c
  out$rh <- rh
  out$dewpoint_c <- dewpoint_c
  out$wet_bulb <- wet_bulb_temperature(temp_c, rh)
  out$heat_index <- heat_index(temp_c, rh)
  out$wbgt <- wbgt_simple(temp_c, dewpoint_c)
  out$humidex <- humidex(temp_c, dewpoint_c)

  wind <- extract_var("sfcWind")
  if (!is.null(wind)) {
    out$wind_speed <- wind
    tmrt_vals <- NULL
    if (isTRUE(solar_load)) {
      solar <- extract_var("rsds")
      if (!is.null(solar)) {
        out$solar_radiation <- solar
        tmrt_vals <- mean_radiant_temperature(temp_c, solar, wind)
      }
    }
    out$utci <- utci(temp_c, wind_speed = wind, dewpoint_c = dewpoint_c, tmrt = tmrt_vals)
    out$utci_stress <- utci_category(out$utci)
  }

  out$wbgt_risk <- wbgt_risk_category(out$wbgt)
  out$heat_index_risk <- heat_index_risk_category(out$heat_index)
  out
}
