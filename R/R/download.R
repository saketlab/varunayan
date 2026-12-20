.CDS_KEY_URL <- "https://cds.climate.copernicus.eu/how-to-api"

.require_cds_credentials <- function() {
  if (!get_cds_credentials(silent = TRUE)) {
    stop(errorCondition(paste0(
      "Cannot find the CDS credentials. Do one of these steps:\n",
      "  1. Create the ~/.cdsapirc file with your API key, or\n",
      "  2. Run setup_cds_credentials(key = 'your-api-key')\n\n",
      "Get your API key from: ", .CDS_KEY_URL
    ), class = "cds_auth_error"))
  }
}

.stop_cds_auth_failed <- function() {
  stop(errorCondition(paste0(
    "Authentication failed. Examine your CDS API credentials.\n",
    "Run setup_cds_credentials(key = 'your-api-key') with a correct key.\n",
    "Get your API key from: ", .CDS_KEY_URL
  ), class = "cds_auth_error"))
}

# ERA5 data download functions that use ecmwfr

.is_cds_auth_error <- function(message) {
  grepl("\\b401\\b|unauthori[sz]ed|authentication", message, ignore.case = TRUE, perl = TRUE)
}

.stop_cds_request_failed <- function(...) {
  stop(errorCondition(paste0(...), class = "cds_request_failed"))
}

# wf_request() returns its request object on timeout
.cds_result_path <- function(result) {
  if (is.null(result) || is.character(result)) {
    return(result)
  }
  stop("Timeout of the CDS request: the job did not finish in time.", call. = FALSE)
}

.is_size_error <- function(err_msg) {
  grepl("cost limits|too large", err_msg, ignore.case = TRUE)
}

# If the error is related to size, signal the cds_request_too_large condition.
# The function treats "Request has failed" as size-related only for ranges > 400 days.
signal_if_too_large <- function(err_msg, start_date, end_date) {
  range_days <- as.numeric(as.Date(end_date) - as.Date(start_date))
  is_generic <- grepl("Request has failed", err_msg) && range_days > 400
  if (.is_size_error(err_msg) || is_generic) {
    cond <- simpleCondition(
      message = paste0("The CDS request is too large: ", err_msg),
      call = sys.call(-2)
    )
    class(cond) <- c("cds_request_too_large", "error", "condition")
    stop(cond)
  }
}

# Variables that the monthly-means product does not supply (they must use hourly reanalysis)
.MONTHLY_MEANS_UNSUPPORTED <- c(
  "maximum_2m_temperature_since_previous_post_processing",
  "minimum_2m_temperature_since_previous_post_processing",
  "maximum_total_precipitation_rate_since_previous_post_processing",
  "minimum_total_precipitation_rate_since_previous_post_processing",
  "10m_wind_gust_since_previous_post_processing",
  "mx2t", "mn2t", "mxtpr", "mntpr", "fg10"
)

.monthly_means <- function(frequency, variables) {
  frequency %in% c("monthly", "yearly") && !any(variables %in% .MONTHLY_MEANS_UNSUPPORTED)
}

#' Configure CDS credentials for ERA5 data access
#'
#' This function configures the Copernicus Climate Data Store (CDS) credentials
#' for ERA5 downloads. The function examines the credentials in this order:
#' 1. The `key` argument that you give directly
#' 2. `CDS_API_KEY` environment variable
#' 3. `~/.cdsapirc` file
#'
#' @param key Your CDS API key (UUID format). If NULL, the function tries to read
#'   the key from the `CDS_API_KEY` environment variable or the ~/.cdsapirc file.
#' @param ... Arguments passed to the main function (used by aliases).
#' @return Invisibly, `TRUE` once the key has been registered with 'ecmwfr'. Errors if no key can be found.
#' @export
#' @examplesIf interactive() && nzchar(Sys.getenv("CDS_API_KEY"))
#' setup_cds_credentials()
setup_cds_credentials <- function(key = NULL) {
  if (is.null(key)) {
    env_key <- Sys.getenv("CDS_API_KEY", unset = "")
    if (nzchar(env_key)) {
      key <- env_key
      message("The package uses the CDS API key from the CDS_API_KEY environment variable")
    } else {
      message("You did not give a key. The package tries to read the key from ~/.cdsapirc...")
      creds <- read_cdsapirc()

      if (is.null(creds) || !"key" %in% names(creds)) {
        stop(
          "Cannot find the CDS credentials.\n",
          "Give the credentials with one of these methods:\n",
          "  1. Give the key directly: setup_cds_credentials(key = 'your-api-key')\n",
          "  2. Set the environment variable: Sys.setenv(CDS_API_KEY = 'your-api-key')\n",
          "  3. Create the ~/.cdsapirc file with this format:\n",
          "     url: https://cds.climate.copernicus.eu/api\n",
          "     key: your-api-key-here\n\n",
          "Get your API key from: ", .CDS_KEY_URL
        )
      }

      key <- creds$key
      message("The package found the credentials in ~/.cdsapirc")
    }
  }

  suppressWarnings({
    wf_set_key(key = key)
  })

  message("The CDS credentials are set.")
  message("You can now download ERA5 data with the varunayan functions.")

  invisible(TRUE)
}

# must match Python's era5_request(), which shares the cache key
.era5_request <- function(variables, start_date, end_date, monthly_means, area = NULL,
                          resolution = 0.25, pressure_levels = NULL, statistic = NULL) {
  pressure <- length(pressure_levels) > 0
  levels <- if (pressure) "pressure-levels" else "single-levels"
  variable <- as.list(sort(variables, method = "radix"))
  pressure_level <- if (pressure) as.list(as.character(sort(as.integer(pressure_levels))))
  if (!is.null(statistic)) {
    days <- seq(as.Date(start_date), as.Date(end_date), by = "day")
    request <- list(
      dataset_short_name = paste0("derived-era5-", levels, "-daily-statistics"),
      product_type = "reanalysis", variable = variable, pressure_level = pressure_level,
      year = format(days[1], "%Y"),
      month = as.list(sort(unique(format(days, "%m")))),
      day = as.list(sort(unique(format(days, "%d")))),
      daily_statistic = statistic, time_zone = "utc+00:00", frequency = "1_hourly",
      area = area
    )
    return(Filter(Negate(is.null), request))
  }
  request <- list(
    dataset_short_name = paste0("reanalysis-era5-", levels, if (monthly_means) "-monthly-means"),
    product_type = list(if (monthly_means) "monthly_averaged_reanalysis" else "reanalysis"),
    variable = variable
  )
  request$pressure_level <- pressure_level
  if (monthly_means) {
    # CDS takes every year and month pair, so a chunk is whole years or months of one year
    months <- seq(as.Date(format(as.Date(start_date), "%Y-%m-01")), as.Date(end_date), by = "month")
    request$year <- as.list(unique(format(months, "%Y")))
    request$month <- as.list(sort(unique(format(months, "%m"))))
    request$time <- list("00:00")
  } else {
    request$date <- as.list(format(seq(as.Date(start_date), as.Date(end_date), by = "day")))
    request$time <- as.list(sprintf("%02d:00", 0:23))
  }
  request$area <- area
  request$grid <- list(resolution, resolution)
  request$data_format <- "netcdf"
  request$download_format <- "unarchived"
  request
}

.era5_request_key <- function(request) {
  .source_cache_key(c(list(source = "era5"), request[setdiff(names(request), "target")]))
}

# CDS refuses a request while the user has too many queued for the dataset
.is_queue_full <- function(message) grepl("Maximum number queued requests", message, fixed = TRUE)

.is_zip <- function(path) {
  identical(readBin(path, "raw", 2L), charToRaw("PK"))
}

# a complete download starts with the ZIP, NetCDF3 or HDF5 signature
.is_download <- function(path) {
  if (!file.exists(path) || file.size(path) == 0) {
    return(FALSE)
  }
  head <- readBin(path, "raw", 4L)
  .is_zip(path) || identical(head[1:3], charToRaw("CDF")) || identical(head, as.raw(c(0x89, 0x48, 0x44, 0x46)))
}

# NULL if it cannot move the file; CDS can send a ZIP under the requested .nc name
.cache_download <- function(path, key) {
  source <- .cache_source(key)
  # Python names every CMIP6 archive .zip
  ext <- if (source == "cmip6" || .is_zip(path)) ".zip" else ".nc"
  dest <- file.path(.source_cache_dir(source), paste0(key, ext))
  if (.atomic_write(dest, function(tmp) suppressWarnings(file.rename(path, tmp)) || file.copy(path, tmp))) dest
}

.as_nc <- function(path, output_dir, remove = TRUE) {
  if (.is_zip(path)) extract_zip_to_nc(path, output_dir, remove = remove) else path
}

# cached files are shared, so only files outside the cache are deleted
.drop_downloads <- function(files) unlink(files[!.in_cache(files)])

.in_cache <- function(paths) {
  root <- normalizePath(get_cache_dir(create = FALSE), winslash = "/", mustWork = FALSE)
  startsWith(normalizePath(paths, winslash = "/", mustWork = FALSE), paste0(root, "/"))
}

# without the cache, .cds_download() finds the files as <key>.download in output_dir
.cds_prefetch <- function(requests, output_dir, use_cache = TRUE,
                          keys = vapply(requests, .era5_request_key, "")) {
  workers <- getOption("varunayan.cds_workers", 3L)
  todo <- which(!duplicated(keys) & vapply(keys, function(k) !use_cache || is.null(check_cache(k)), NA))
  if (length(todo) < 2 || workers < 2) {
    return(invisible())
  }
  .require_cds_credentials()
  ensure_output_dir(output_dir)
  targets <- paste0(keys[todo], ".download")
  batch <- lapply(seq_along(todo), function(j) utils::modifyList(requests[[todo[j]]], list(target = targets[j])))
  message(sprintf("The package sends %d requests to CDS, %d at a time...", length(todo), workers))
  tryCatch(
    ecmwfr::wf_request_batch(batch, workers = workers, path = output_dir),
    error = function(e) message("The parallel download stopped: ", conditionMessage(e))
  )
  if (use_cache) {
    for (j in seq_along(todo)) {
      f <- file.path(output_dir, targets[j])
      if (.is_download(f)) .cache_download(f, keys[todo[j]])
      unlink(f)
    }
  }
  invisible()
}

.wf_fetch <- function(request, path, timeout) {
  fetch <- function() wf_request(request = request, transfer = TRUE, path = path)
  .cds_result_path(if (requireNamespace("R.utils", quietly = TRUE)) {
    R.utils::withTimeout(fetch(), timeout = timeout, onTimeout = "error")
  } else {
    fetch()
  })
}

# a size error is signalled at once, so the caller can split the request
.cds_download <- function(request, output_file, use_cache = TRUE, timeout = 3600,
                          retry_attempts = 5, start_date = NULL, end_date = NULL) {
  output_dir <- dirname(path = output_file)
  key <- .era5_request_key(request)
  if (use_cache) {
    cached_file <- check_cache(key)
    if (!is.null(cached_file)) {
      message(sprintf(fmt = "The package uses cached data: %s", basename(path = cached_file)))
      return(.as_nc(cached_file, output_dir, remove = FALSE))
    }
  } else {
    prefetched <- file.path(output_dir, paste0(key, ".download"))
    if (.is_download(prefetched)) {
      return(.as_nc(prefetched, output_dir))
    }
  }
  request$target <- basename(path = output_file)

  .require_cds_credentials()

  message("The package sends the request to Copernicus CDS...")
  message(sprintf(fmt = "Variables: %s", paste(unlist(request$variable), collapse = ", ")))
  if (!is.null(request$pressure_level)) {
    message(sprintf(fmt = "Pressure levels: %s hPa", paste(unlist(request$pressure_level), collapse = ", ")))
  }
  message(sprintf(fmt = "Date range: %s to %s", start_date, end_date))
  if (!is.null(request$area)) {
    a <- request$area
    message(sprintf(fmt = "Area: N:%s, W:%s, S:%s, E:%s", a[1], a[2], a[3], a[4]))
  }
  message("Note: An ERA5 download can take several minutes. The time changes with the data size and the server load.")

  downloaded_file <- NULL
  last_error <- NULL
  failures <- 0
  rate_limit_hits <- 0
  max_rate_limit_hits <- 20

  repeat {
    if (failures > 0) {
      message(sprintf(fmt = "Retry attempt %s/%s", failures, retry_attempts))
      Sys.sleep(5)
    }

    downloaded_file <- tryCatch(.wf_fetch(request, output_dir, timeout), error = function(e) e)
    # wf_request() can return no path
    if (!inherits(downloaded_file, "error")) break
    last_error <- downloaded_file
    downloaded_file <- NULL

    if (.is_cds_auth_error(last_error$message)) {
      .stop_cds_auth_failed()
    } else if (.is_size_error(last_error$message)) {
      signal_if_too_large(last_error$message, start_date, end_date)
    } else if (.is_queue_full(last_error$message) && grepl("daily-statistics", request$dataset_short_name)) {
      # the caller downloads hourly data in its place
      .stop_cds_request_failed(last_error$message)
    } else if (grepl(pattern = "rate.limit|429", last_error$message, ignore.case = TRUE)) {
      rate_limit_hits <- rate_limit_hits + 1
      if (rate_limit_hits > max_rate_limit_hits) {
        .stop_cds_request_failed("The number of rate-limit retries is more than ", max_rate_limit_hits, ". Try again later.")
      }
      wait_secs <- as.numeric(sub(".*wait (\\d+) seconds.*", "\\1", last_error$message))
      if (is.na(wait_secs)) wait_secs <- 60
      warning(sprintf(
        fmt = "CDS applied the rate limit (%d/%d). The package waits %s seconds...",
        rate_limit_hits, max_rate_limit_hits, wait_secs
      ), call. = FALSE)
      Sys.sleep(wait_secs)
      next # skip the 5s sleep at the top because we waited already
    } else if (grepl(pattern = "timeout|time.*out", last_error$message, ignore.case = TRUE)) {
      failures <- failures + 1
      warning(sprintf(fmt = "Timeout on attempt %s. The package tries again...", failures), call. = FALSE)
    } else if (grepl(pattern = "queue|busy|server", last_error$message, ignore.case = TRUE)) {
      failures <- failures + 1
      warning(sprintf(fmt = "The CDS server is busy on attempt %s. The package tries again...", failures), call. = FALSE)
    } else {
      failures <- failures + 1
      warning(sprintf(fmt = "Download failed on attempt %s: %s", failures, last_error$message), call. = FALSE)
    }

    if (failures > retry_attempts) {
      err_msg <- last_error$message

      signal_if_too_large(err_msg, start_date, end_date)

      .stop_cds_request_failed(
        sprintf("Download failed after %d attempts: ", failures),
        err_msg, "\n",
        "Examine your internet connection and the CDS service status at: https://cds.climate.copernicus.eu/"
      )
    }
  }

  raw_file <- if (length(downloaded_file) && file.exists(downloaded_file)) {
    downloaded_file
  } else {
    find_download(output_file, request$target)
  }
  cached_file <- if (use_cache) .cache_download(raw_file, key)
  final_file <- if (is.null(cached_file)) .as_nc(raw_file, output_dir) else .as_nc(cached_file, output_dir, remove = FALSE)
  message(sprintf(fmt = "Download completed: %s", paste(basename(final_file), collapse = ", ")))
  final_file
}

#' Download ERA5 single-level data with ecmwfr
#'
#' @param variables Character vector of variable names
#' @param start_date Date object or character string (YYYY-MM-DD)
#' @param end_date Date object or character string (YYYY-MM-DD)
#' @param area Numeric vector of 4 elements: c(north, west, south, east) in decimal degrees
#' @param resolution Numeric value for grid resolution (default: 0.25 degrees)
#' @param frequency Character string: "hourly", "daily", "monthly"
#' @param output_file Character string path for output NetCDF file
#' @param timeout Numeric value for request timeout in seconds (default: 3600)
#' @param retry_attempts Integer number of retry attempts (default: 5)
#' @param use_cache If TRUE, use cached data when it is available (default: TRUE)
#' @param verbose Logical. If TRUE, print progress messages
#' @param statistic ECMWF daily statistic (`"daily_mean"`, `"daily_sum"`,
#'   `"daily_maximum"` or `"daily_minimum"`) to download in place of hourly
#'   data, or `NULL`
#' @return Paths to the NetCDF files: the cached file on a cache hit
download_era5_single <- function(variables, start_date, end_date, area = NULL,
                                 resolution = 0.25, frequency = "hourly", output_file,
                                 timeout = 3600, retry_attempts = 5, use_cache = TRUE,
                                 verbose = FALSE, statistic = NULL) {
  request <- .era5_request(
    variables, start_date, end_date, .monthly_means(frequency, variables), area, resolution,
    statistic = statistic
  )
  .cds_download(request, output_file, use_cache, timeout, retry_attempts, start_date, end_date)
}

#' Download ERA5 pressure-level data with ecmwfr
#'
#' @param variables Character vector of variable names
#' @param pressure_levels Character vector of pressure levels (e.g., c("1000", "850", "500"))
#' @param start_date Date object or character string (YYYY-MM-DD)
#' @param end_date Date object or character string (YYYY-MM-DD)
#' @param area Numeric vector of 4 elements: c(north, west, south, east) in decimal degrees
#' @param resolution Numeric value for grid resolution (default: 0.25 degrees)
#' @param frequency Character string: "hourly", "daily", "monthly"
#' @param output_file Character string path for output NetCDF file
#' @param timeout Numeric value for request timeout in seconds (default: 3600)
#' @param retry_attempts Integer number of retry attempts (default: 5)
#' @param use_cache If TRUE, use cached data when it is available (default: TRUE)
#' @param verbose Logical. If TRUE, print progress messages
#' @param statistic ECMWF daily statistic (`"daily_mean"`, `"daily_sum"`,
#'   `"daily_maximum"` or `"daily_minimum"`) to download in place of hourly
#'   data, or `NULL`
#' @return Paths to the NetCDF files: the cached file on a cache hit
download_era5_pressure <- function(variables, pressure_levels, start_date, end_date,
                                   area = NULL, resolution = 0.25, frequency = "hourly",
                                   output_file, timeout = 3600, retry_attempts = 5,
                                   use_cache = TRUE, verbose = FALSE, statistic = NULL) {
  request <- .era5_request(
    variables, start_date, end_date, .monthly_means(frequency, variables), area, resolution,
    pressure_levels, statistic
  )
  .cds_download(request, output_file, use_cache, timeout, retry_attempts, start_date, end_date)
}

# CDS zips one file per variable type; unique names keep chunks from colliding
extract_zip_to_nc <- function(zip_file, output_dir, remove = TRUE) {
  message(sprintf(fmt = "The package extracts the ZIP file: %s", basename(path = zip_file)))

  temp_extract_dir <- tempfile("extracted", tmpdir = output_dir)
  dir.create(temp_extract_dir, showWarnings = FALSE)
  on.exit(unlink(temp_extract_dir, recursive = TRUE), add = TRUE)

  unzip(zip_file, exdir = temp_extract_dir)
  nc_files <- list.files(temp_extract_dir, pattern = "\\.nc$", full.names = TRUE)
  if (length(x = nc_files) == 0) {
    stop("The ZIP archive does not contain NetCDF files: ", zip_file)
  }

  base <- file_path_sans_ext(basename(path = zip_file))
  out <- vapply(nc_files, function(f) {
    dest <- tempfile(base, tmpdir = output_dir, fileext = ".nc")
    if (!suppressWarnings(file.rename(f, dest))) file.copy(f, dest)
    dest
  }, "", USE.NAMES = FALSE)
  if (remove) unlink(zip_file)
  out
}

find_download <- function(output_file, target) {
  base_dir <- dirname(path = output_file)
  possible_files <- c(
    output_file,
    file.path(base_dir, paste0(file_path_sans_ext(basename(path = output_file)), ".zip")),
    file.path(base_dir, target)
  )
  found <- possible_files[file.exists(possible_files)]
  if (length(found) == 0) {
    stop("Cannot find the downloaded file. The package looked for these files: ", paste(possible_files, collapse = ", "))
  }
  found[1]
}

.varunayan_cache <- new.env(parent = emptyenv())

#' Validate ERA5 variable names
#'
#' @param variables Character vector of variable names to validate
#' @param dataset_type Character string: "single" or "pressure"
#' @return Logical vector that shows which variables are valid
validate_era5_variables <- function(variables, dataset_type) {
  cache_key <- paste0("valid_vars_", dataset_type)

  if (!exists(cache_key, envir = .varunayan_cache)) {
    if (dataset_type == "single") {
      valid_vars <- get_single_level_variable_names()
    } else if (dataset_type == "pressure") {
      valid_vars <- get_pressure_level_variable_names()
    } else {
      stop("Invalid dataset_type. It must be 'single' or 'pressure'")
    }
    assign(cache_key, valid_vars, envir = .varunayan_cache)
  } else {
    valid_vars <- get(cache_key, envir = .varunayan_cache)
  }

  variables %in% valid_vars
}

#' Get all valid single-level variable names
#'
#' @return Character vector of valid single-level variable names
get_single_level_variable_names <- function() {
  c(
    "2m_temperature", "surface_pressure", "mean_sea_level_pressure",
    "total_precipitation", "convective_precipitation", "large_scale_precipitation",
    "10m_u_component_of_wind", "10m_v_component_of_wind",
    "surface_solar_radiation_downwards", "surface_thermal_radiation_downwards",
    "2m_dewpoint_temperature", "skin_temperature", "total_cloud_cover",
    "low_cloud_cover", "medium_cloud_cover", "high_cloud_cover",
    "surface_latent_heat_flux", "surface_sensible_heat_flux",
    "evaporation", "runoff", "soil_temperature_level_1",
    "soil_temperature_level_2", "soil_temperature_level_3",
    "soil_temperature_level_4", "volumetric_soil_water_layer_1",
    "volumetric_soil_water_layer_2", "volumetric_soil_water_layer_3",
    "volumetric_soil_water_layer_4", "snow_depth", "snow_density",
    "maximum_2m_temperature_since_previous_post_processing",
    "minimum_2m_temperature_since_previous_post_processing"
  )
}

#' Get all valid pressure-level variable names
#'
#' @return Character vector of valid pressure-level variable names
get_pressure_level_variable_names <- function() {
  c(
    "temperature", "u_component_of_wind", "v_component_of_wind",
    "geopotential", "relative_humidity", "specific_humidity",
    "vertical_velocity", "vorticity", "divergence"
  )
}
