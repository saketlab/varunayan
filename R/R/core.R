# Download and process ERA5 data for custom regions

# CDS API field limits (from https://forum.ecmwf.int/t/cdsapi-limitations-and-restrictions/1639)
# A "field" = 1 variable x 1 time step (x 1 pressure level if applicable)
CDS_FIELD_LIMIT_HOURLY <- 120000L # reanalysis (hourly/daily)
CDS_FIELD_LIMIT_MONTHLY <- 10000L # monthly-means product

#' Calculate the optimal chunk size for the CDS field limits
#'
#' The function uses 90% of the CDS limit to keep a margin. For monthly
#' frequency, it returns the maximum number of years. For hourly or daily
#' frequency, it returns the maximum number of days, at most a year, so that
#' long requests become several jobs that CDS runs side by side.
#'
#' @param n_variables Number of variables
#' @param frequency "hourly", "daily", or "monthly"
#' @param n_pressure_levels Number of pressure levels (1 for single-level)
#' @return Integer: maximum years (monthly) or maximum days (hourly/daily) for each chunk
#' @keywords internal
compute_optimal_chunk_size <- function(n_variables, frequency,
                                       n_pressure_levels = 1L) {
  n_vars <- as.integer(n_variables) * as.integer(n_pressure_levels)

  if (frequency == "monthly") {
    max_years <- (CDS_FIELD_LIMIT_MONTHLY * 0.9) %/% (n_vars * 12L)
    return(as.integer(max(min(max_years, 30L), 1L)))
  }

  max_days <- (CDS_FIELD_LIMIT_HOURLY * 0.9) %/% (n_vars * 24L)
  as.integer(min(max(max_days, 1L), 366L))
}

.year_start <- function(y) as.Date(sprintf("%d-01-01", y))
.year_end <- function(y) as.Date(sprintf("%d-12-31", y))
.year <- function(d) as.integer(format(d, "%Y"))
.month <- function(d) as.integer(format(d, "%m"))

.DAILY_STATISTICS <- c(sum = "daily_sum", max = "daily_maximum", min = "daily_minimum", mean = "daily_mean")

# as Python's _era5_chunks(); CDS takes every year x month pair of a monthly chunk
.era5_chunks <- function(start_dt, end_dt, frequency, variables, n_levels = 1L, resolution = 0.25) {
  start_dt <- as.Date(start_dt)
  end_dt <- as.Date(end_dt)
  chunk <- function(vars, product, start, end, statistic = NULL) {
    list(
      variables = vars, product = product, statistic = statistic, start = start, end = end,
      shift = .needs_shift(product, frequency, vars)
    )
  }
  days_in <- function(vars, product, start, end, statistic = NULL) {
    days <- compute_optimal_chunk_size(length(vars), "hourly", n_levels)
    lapply(seq(start, end, by = days), function(s) chunk(vars, product, s, min(s + days - 1L, end), statistic))
  }

  if (frequency %in% c("daily", "weekly") && resolution == 0.25) {
    groups <- split(variables, .DAILY_STATISTICS[vapply(variables, .aggregation_method, "")])
    # a request covers one year
    return(unlist(lapply(sort(names(groups)), function(stat) {
      unlist(lapply(seq(.year(start_dt), .year(end_dt)), function(y) {
        days_in(groups[[stat]], "daily", max(start_dt, .year_start(y)), min(end_dt, .year_end(y)), stat)
      }), recursive = FALSE)
    }), recursive = FALSE))
  }

  monthly <- frequency %in% c("monthly", "yearly")
  hourly_vars <- if (monthly) intersect(variables, .MONTHLY_MEANS_UNSUPPORTED) else variables
  monthly_vars <- setdiff(variables, hourly_vars)
  chunks <- list()

  if (length(monthly_vars)) {
    sy <- .year(start_dt)
    ey <- .year(end_dt)
    spans <- if (sy == ey) {
      list(c(start_dt, end_dt))
    } else {
      first <- if (.month(start_dt) > 1L) sy + 1L else sy
      last <- if (.month(end_dt) < 12L) ey - 1L else ey
      years <- compute_optimal_chunk_size(length(monthly_vars), "monthly", n_levels)
      full <- if (first <= last) {
        lapply(seq(first, last, by = years), function(y) c(.year_start(y), .year_end(min(y + years - 1L, last))))
      }
      c(
        if (first > sy) list(c(start_dt, .year_end(sy))),
        full,
        if (last < ey) list(c(.year_start(ey), end_dt))
      )
    }
    chunks <- lapply(spans, function(s) chunk(monthly_vars, "monthly", s[1], s[2]))
  }
  if (length(hourly_vars)) chunks <- c(chunks, days_in(hourly_vars, "hourly", start_dt, end_dt))
  chunks
}

# as Python's _needs_shift()
.needs_shift <- function(product, frequency, variables) {
  product == "hourly" && frequency != "hourly" && any(.is_period_var(variables))
}

# a day of period-ending values runs 01:00 to 00:00, as Python's _to_period_start()
.to_period_start <- function(data, start, end, shift = TRUE) {
  if (shift) {
    vars <- unique(data$variable)
    p <- data$variable %in% vars[.is_period_var(vars)]
    data$datetime[p] <- data$datetime[p] - 3600
  }
  d <- as.Date(data$datetime, tz = "UTC")
  data[d >= as.Date(start) & d <= as.Date(end), , drop = FALSE]
}

# only maxima and minima give the same result in two steps; as Python's _process_to_months()
.to_months <- function(data) {
  methods <- vapply(unique(data$variable), .aggregation_method, "")
  if (!length(methods) || !all(methods %in% c("max", "min"))) {
    return(data)
  }
  dt <- data.table::as.data.table(data)[!is.na(value)]
  # formatting every row is slow
  times <- unique(dt$datetime)
  months <- as.POSIXct(format(times, "%Y-%m-01", tz = "UTC"), tz = "UTC")
  dt[, datetime := months[match(datetime, times)]]
  by <- intersect(c("datetime", "latitude", "longitude", "pressure_level", "variable"), names(dt))
  as.data.frame(dt[, list(value = if (methods[[.BY$variable]] == "max") max(value) else min(value)), by = by])
}

# as Python's _split_chunk()
.split_chunk <- function(start, end, monthly, depth) {
  span <- as.numeric(end - start)
  if (depth > 6 || (!monthly && span < 30)) {
    stop(
      "The request is still too large after the split to ", span, " days (depth ", depth,
      "). Decrease the area or the resolution.",
      call. = FALSE
    )
  }
  mid <- start + floor(span / 2)
  if (monthly && .year(end) > .year(start)) {
    mid <- .year_start(.year(start) + (.year(end) - .year(start) + 1L) %/% 2L)
  } else if (monthly) {
    mid <- as.Date(format(mid, "%Y-%m-01"))
    if (mid <= start) mid <- seq(as.Date(format(start, "%Y-%m-01")), by = "month", length.out = 2L)[2]
  }
  if (mid <= start || mid > end) {
    stop("Cannot divide the range ", start, " to ", end, " more. Decrease the area or the resolution.", call. = FALSE)
  }
  list(c(start, mid - 1), c(mid, end))
}

# Temperature variables for conversion from Kelvin to Celsius
TEMP_VARS <- c(
  "2m_temperature", "2m_dewpoint_temperature", "skin_temperature",
  "sea_surface_temperature", "soil_temperature_level_1",
  "soil_temperature_level_2", "soil_temperature_level_3",
  "soil_temperature_level_4", "temperature",
  "maximum_2m_temperature_since_previous_post_processing",
  "minimum_2m_temperature_since_previous_post_processing",
  "t2m", "d2m", "skt", "sst", "stl1", "stl2", "stl3", "stl4", "t",
  "mx2t", "mn2t"
)

# Precipitation/accumulation variables for conversion from meters to mm
PRECIP_VARS <- c(
  "total_precipitation", "convective_precipitation",
  "large_scale_precipitation", "snowfall",
  "total_evaporation", "evaporation",
  "tp", "cp", "lsp", "sf", "e"
)

# CDS aligns the output grid to the corner of the area, so snap the area
# (north, west, south, east) outward to multiples of the resolution. The cells
# then lie on the standard ERA5 grid, as in the Python package.
grid_area <- function(area, resolution) {
  k <- 1 / resolution
  c(
    min(ceiling(area[[1]] * k - 1e-9) / k, 90), max(floor(area[[2]] * k + 1e-9) / k, -180),
    max(floor(area[[3]] * k + 1e-9) / k, -90), min(ceiling(area[[4]] * k - 1e-9) / k, 180)
  )
}

#' Convert ERA5 units to user-friendly units
#'
#' This function converts temperature from Kelvin to Celsius. It converts precipitation from meters to mm.
#'
#' @param data data.frame of ERA5 data with 'variable' and 'value' columns
#' @return data.frame with converted units
#' @keywords internal
convert_era5_units <- function(data) {
  if (!"variable" %in% names(data) || !"value" %in% names(data)) {
    return(data)
  }

  if (inherits(data$value, "units")) {
    data$value <- as.numeric(x = data$value)
  }

  temp_mask <- data$variable %in% TEMP_VARS
  if (any(temp_mask)) {
    data$value[temp_mask] <- data$value[temp_mask] - 273.15
  }

  precip_mask <- data$variable %in% PRECIP_VARS
  if (any(precip_mask)) {
    data$value[precip_mask] <- data$value[precip_mask] * 1000
  }

  data
}

validate_era5_inputs <- function(dataset_type, variables, start_date, end_date) {
  dataset_type <- tolower(x = dataset_type)
  if (!dataset_type %in% c("single", "pressure")) {
    stop("Invalid dataset_type: ", dataset_type, ". It must be 'single' or 'pressure'")
  }

  valid_vars <- validate_era5_variables(variables, dataset_type)
  if (!all(valid_vars)) {
    stop(
      "Incorrect variables for ", dataset_type, " dataset: ",
      paste(variables[!valid_vars], collapse = ", ")
    )
  }

  dates <- c(as.Date(x = start_date), as.Date(x = end_date))
  if (dates[1] > dates[2]) stop("The start date must be before the end date")

  list(dataset_type = dataset_type, start_dt = dates[1], end_dt = dates[2])
}

download_era5_data <- function(dataset_type, variables, start_dt, end_dt, area,
                               resolution, frequency, output_dir, request_id,
                               pressure_levels = NULL, save_raw = FALSE, use_cache = TRUE,
                               verbose = FALSE, source = "cds") {
  resolved <- .resolve_era5_source(
    source, variables, dataset_type, resolution, frequency, start_dt, end_dt
  )
  if (source == "auto") message(sprintf("ERA5 source: %s (%s)", resolved$source, resolved$reason))
  if (dataset_type != "pressure") pressure_levels <- NULL
  chunks <- if (resolved$source == "aws_s3") {
    .aws_s3_chunks(start_dt, end_dt, frequency, variables)
  } else {
    .era5_chunks(
      start_dt, end_dt, frequency, variables, max(length(pressure_levels), 1L), resolution
    )
  }
  message(sprintf(fmt = "The package downloads %d chunk(s)", length(chunks)))

  s3_parts <- function(ch) {
    files <- download_era5_aws_s3(ch$variables, ch$start, ch$end, area, output_dir, use_cache, verbose)
    list(list(files = files, chunk = ch))
  }
  s3_fallback <- function(ch) {
    if (source == "auto" && is.null(.aws_s3_refusal(ch$variables, dataset_type, resolution, ch$end))) {
      unlist(lapply(.aws_s3_chunks(ch$start, ch$end, frequency, ch$variables), s3_parts), recursive = FALSE)
    }
  }
  queue_full <- FALSE

  # a shifted chunk needs 00:00 of the next day
  last_day <- function(ch) ch$end + ch$shift

  download_chunk <- function(ch, chunk_id, depth = 0) {
    if (verbose) message(sprintf(fmt = "\nChunk %s: %s to %s", chunk_id, ch$start, ch$end))
    if (ch$product == "aws_s3") {
      return(s3_parts(ch))
    }
    if (queue_full && !is.null(parts <- s3_fallback(ch))) {
      return(parts)
    }
    args <- list(
      variables = ch$variables, start_date = ch$start, end_date = last_day(ch), area = area,
      resolution = resolution, frequency = if (ch$product == "monthly") "monthly" else "hourly",
      statistic = ch$statistic,
      output_file = file.path(output_dir, sprintf("%s_chunk%s.nc", request_id, chunk_id)),
      use_cache = use_cache, verbose = verbose
    )
    if (!is.null(pressure_levels)) args$pressure_levels <- pressure_levels
    tryCatch(
      list(list(files = do.call(if (is.null(pressure_levels)) download_era5_single else download_era5_pressure, args), chunk = ch)),
      cds_request_too_large = function(e) {
        halves <- .split_chunk(ch$start, ch$end, ch$product == "monthly", depth)
        message(sprintf(
          "The chunk is too large (%s to %s). The package divides it at %s (depth %d)...",
          ch$start, ch$end, halves[[2]][1], depth + 1
        ))
        unlist(lapply(seq_along(halves), function(h) {
          download_chunk(
            utils::modifyList(ch, list(start = halves[[h]][1], end = halves[[h]][2])),
            paste0(chunk_id, letters[h]), depth + 1
          )
        }), recursive = FALSE)
      },
      cds_request_failed = function(e) {
        if (ch$product != "daily") {
          queue_full <<- .is_queue_full(conditionMessage(e))
          parts <- if (queue_full) s3_fallback(ch)
          if (is.null(parts)) stop(e)
          warning("The CDS queue is full; the package reads ERA5 from AWS S3", call. = FALSE)
          return(parts)
        }
        message("CDS did not run the daily statistics (", conditionMessage(e), "). The package downloads hourly data.")
        hourly <- utils::modifyList(ch, list(product = "hourly", statistic = NULL))
        hourly$shift <- .needs_shift("hourly", frequency, ch$variables)
        download_chunk(hourly, chunk_id, depth)
      }
    )
  }

  parts <- unlist(
    lapply(seq_along(chunks), function(i) download_chunk(chunks[[i]], as.character(i))),
    recursive = FALSE
  )
  data <- combine_netcdf_files(lapply(parts, function(p) {
    if (p$chunk$product == "aws_s3" && frequency != "hourly") {
      return(as.data.frame(data.table::rbindlist(lapply(p$files, .aws_s3_means, frequency))))
    }
    rows <- as.data.frame(data.table::rbindlist(lapply(p$files, process_netcdf_to_dataframe)))
    if (p$chunk$product == "monthly") {
      return(rows)
    }
    rows <- .to_period_start(rows, p$chunk$start, p$chunk$end, p$chunk$shift)
    if (frequency %in% c("monthly", "yearly") && !save_raw) .to_months(rows) else rows
  }))
  files <- unlist(lapply(parts, `[[`, "files"))
  if (!save_raw) .drop_downloads(files)
  list(data = data, files = files)
}

#' Download and process ERA5 data for a GeoJSON region
#'
#' @param request_id Unique identifier for the data request
#' @param variables List of ERA5 variables to download
#' @param start_date Start date in "YYYY-MM-DD" format
#' @param end_date End date in "YYYY-MM-DD" format
#' @param json_file Path to the GeoJSON file that defines the region
#' @param dataset_type Type of dataset ("single" or "pressure")
#' @param pressure_levels Pressure levels for pressure dataset
#' @param frequency Temporal frequency ("hourly", "daily", "monthly")
#' @param resolution Spatial resolution in degrees (default: 0.25)
#' @param save_raw If TRUE, save the raw downloaded files
#' @param output_dir Directory for the saved files (default: tempdir())
#' @param use_cache If TRUE, use cached data when it is available (default: TRUE)
#' @param convert_units If TRUE, convert units to user-friendly formats (default: TRUE).
#'   When TRUE, the function returns temperature variables in Celsius (converted from Kelvin).
#'   It returns precipitation variables in mm (converted from meters).
#' @param accumulation For accumulated variables (precipitation, evaporation,
#'   radiation) at daily or coarser frequency: `"total"` (default, the sum over
#'   each period) or `"daily_mean"` (the mean daily amount, for example mm/day).
#' @param verbose If TRUE, print detailed progress messages
#' @param level `"union"` (default) returns one row for each grid cell inside
#'   the union of all the features. `"feature"` returns one row for each
#'   feature (for example, each district), with the mean of the cells inside
#'   it. Such rows have a `feature_id` column (the row number of the feature)
#'   and the feature properties in place of `latitude` and `longitude`. A
#'   feature smaller than a grid cell gets the nearest cell.
#' @param source Data source. `"cds"` is the Copernicus Climate Data Store.
#'   `"aws_s3"` is the public `nsf-ncar-era5` mirror, which needs no
#'   credentials and holds single-level analysis variables at 0.25 degrees.
#'   `"auto"` (default) uses the mirror for requests it can serve when there
#'   are no CDS credentials or the request is short or gridded hourly to
#'   weekly data. It also uses the mirror if the CDS queue is full.
#' @param ... Arguments passed to the main function (used by aliases).
#'
#' @return data.frame with processed climate data. When `convert_units = TRUE`:
#'   \itemize{
#'     \item Temperature variables (e.g., 2m_temperature): Celsius
#'     \item Precipitation variables (e.g., total_precipitation): mm
#'     \item Other variables: original ERA5 units
#'   }
#'   A day runs from 01:00 to 00:00 UTC of the next day for totals, maxima and
#'   minima, and from 00:00 to 23:00 for other variables, as in ECMWF's daily
#'   statistics.
#' @export
#' @examplesIf interactive()
#' region <- system.file("extdata", "region.geojson", package = "varunayan")
#' setup_cds_credentials(key = "your-cds-api-key")
#'
#' data <- era5ify_geojson(
#'   request_id = "my_request",
#'   variables = c("2m_temperature", "total_precipitation"),
#'   start_date = "2023-01-01",
#'   end_date = "2023-01-31",
#'   json_file = region
#' )
#' # Temperature is in Celsius. Precipitation is in mm.
era5ify_geojson <- function(request_id, variables, start_date, end_date, json_file,
                            dataset_type = "single", pressure_levels = NULL,
                            frequency = "hourly", resolution = 0.25,
                            save_raw = FALSE, output_dir = tempdir(), use_cache = TRUE,
                            convert_units = TRUE, accumulation = "total",
                            verbose = FALSE, level = c("union", "feature"),
                            source = c("auto", "cds", "aws_s3")) {
  .check_accumulation(accumulation)
  level <- match.arg(level)
  source <- match.arg(source)
  if (!grepl(pattern = "^https?://", json_file) && !file.exists(json_file)) {
    stop("Cannot find the GeoJSON file: ", json_file)
  }

  validated <- validate_era5_inputs(dataset_type, variables, start_date, end_date)

  regions <- st_read(json_file, quiet = TRUE)
  bbox <- st_bbox(regions)
  area <- grid_area(c(bbox[["ymax"]], bbox[["xmin"]], bbox[["ymin"]], bbox[["xmax"]]), resolution)

  if (verbose) {
    message("The ERA5 data download for the GeoJSON region starts")
    message(sprintf(fmt = "Request ID: %s", request_id))
    message(sprintf(fmt = "Bounding box: N:%s, W:%s, S:%s, E:%s", round(area[1], 3), round(area[2], 3), round(area[3], 3), round(area[4], 3)))
  }

  result <- download_era5_data(
    validated$dataset_type, variables, validated$start_dt,
    validated$end_dt, area, resolution, frequency,
    output_dir, request_id, pressure_levels, save_raw, use_cache, verbose,
    source = source
  )

  processed_data <- filter_dataframe_by_geojson(result$data, regions)
  processed_data <- era5_grid_output(processed_data, frequency, convert_units, accumulation)

  if (level == "feature") {
    regions$feature_id <- seq_len(nrow(regions))
    regions <- st_make_valid(regions)
    # feature_id is the row number, so properties attach by indexing
    agg <- aggregate_to_polygons(
      processed_data, regions,
      value_col = "value", method = "point_in_polygon", polygon_id_cols = "feature_id",
      fill_empty = TRUE, by = setdiff(names(processed_data), c("latitude", "longitude", "value"))
    )
    processed_data <- cbind(
      st_drop_geometry(regions)[agg$feature_id, , drop = FALSE],
      agg[setdiff(names(agg), "feature_id")]
    )
    rownames(processed_data) <- NULL
  }

  message("The package processed all the data.")
  message(sprintf(fmt = "Final dataset: %s data points", nrow(x = processed_data)))
  processed_data
}

#' Download and process ERA5 data for a bounding box
#'
#' @param request_id Unique identifier for the data request.
#' @param variables List of ERA5 variables to download.
#' @param start_date Start date in "YYYY-MM-DD" format.
#' @param end_date End date in "YYYY-MM-DD" format.
#' @param north Northern latitude boundary.
#' @param south Southern latitude boundary.
#' @param east Eastern longitude boundary.
#' @param west Western longitude boundary.
#' @param dataset_type Type of dataset ("single" or "pressure").
#' @param pressure_levels Pressure levels for pressure dataset.
#' @param frequency Temporal frequency ("hourly", "daily", "monthly").
#' @param resolution Spatial resolution in degrees (default: 0.25).
#' @param save_raw If TRUE, save the raw downloaded files.
#' @param output_dir Directory for the saved files (default: tempdir()).
#' @param use_cache If TRUE, use cached data when it is available (default: TRUE).
#' @param convert_units If TRUE, convert units to user-friendly formats (default: TRUE).
#'   When TRUE, the function returns temperature variables in Celsius (converted from Kelvin).
#'   It returns precipitation variables in mm (converted from meters).
#' @param accumulation For accumulated variables (precipitation, evaporation,
#'   radiation) at daily or coarser frequency: `"total"` (default, the sum over
#'   each period) or `"daily_mean"` (the mean daily amount, for example mm/day).
#' @param verbose If TRUE, print detailed progress messages.
#' @param source Data source. `"cds"` is the Copernicus Climate Data Store.
#'   `"aws_s3"` is the public `nsf-ncar-era5` mirror, which needs no
#'   credentials and holds single-level analysis variables at 0.25 degrees.
#'   `"auto"` (default) uses the mirror for requests it can serve when there
#'   are no CDS credentials or the request is short or gridded hourly to
#'   weekly data. It also uses the mirror if the CDS queue is full.
#' @param ... Arguments passed to the main function (used by aliases).
#'
#' @return data.frame with processed climate data. When `convert_units = TRUE`:
#'   \itemize{
#'     \item Temperature variables (e.g., 2m_temperature): Celsius
#'     \item Precipitation variables (e.g., total_precipitation): mm
#'     \item Other variables: original ERA5 units
#'   }
#'   A day runs from 01:00 to 00:00 UTC of the next day for totals, maxima and
#'   minima, and from 00:00 to 23:00 for other variables, as in ECMWF's daily
#'   statistics.
#' @export
#' @examplesIf interactive()
#' setup_cds_credentials(key = "your-cds-api-key")
#'
#' data <- era5ify_bbox(
#'   request_id = "my_request",
#'   variables = c("2m_temperature", "total_precipitation"),
#'   start_date = "2023-01-01",
#'   end_date = "2023-01-31",
#'   north = 40, south = 35, east = -70, west = -75
#' )
#' # Temperature is in Celsius. Precipitation is in mm.
era5ify_bbox <- function(request_id, variables, start_date, end_date,
                         north, south, east, west,
                         dataset_type = "single", pressure_levels = NULL,
                         frequency = "hourly", resolution = 0.25,
                         save_raw = FALSE, output_dir = tempdir(), use_cache = TRUE,
                         convert_units = TRUE, accumulation = "total",
                         verbose = FALSE, source = c("auto", "cds", "aws_s3")) {
  .check_accumulation(accumulation)
  source <- match.arg(source)
  if (north <= south) stop("The north boundary must be more than the south boundary")
  if (east <= west) stop("The east boundary must be more than the west boundary")
  if (north > 90 || south < -90 || abs(east) > 180 || abs(west) > 180) {
    stop("Incorrect coordinates. Latitude must be between -90 and 90. Longitude must be between -180 and 180.")
  }

  validated <- validate_era5_inputs(dataset_type, variables, start_date, end_date)
  area <- grid_area(c(north, west, south, east), resolution)

  if (verbose) {
    message("The ERA5 data download for the bounding box starts")
    message(sprintf(fmt = "Request ID: %s", request_id))
    message(sprintf(fmt = "Bounding box: N:%s, S:%s, E:%s, W:%s", north, south, east, west))
  }

  result <- download_era5_data(
    validated$dataset_type, variables, validated$start_dt,
    validated$end_dt, area, resolution, frequency,
    output_dir, request_id, pressure_levels, save_raw, use_cache, verbose,
    source = source
  )

  # the download area is snapped outward to the grid
  d <- result$data
  eps <- 1e-6
  processed_data <- d[d$latitude >= south - eps & d$latitude <= north + eps &
    d$longitude >= west - eps & d$longitude <= east + eps, , drop = FALSE]
  processed_data <- era5_grid_output(processed_data, frequency, convert_units, accumulation)

  if (verbose) message("The package processed all the data.")
  message(sprintf(fmt = "Downloaded %s data points", nrow(x = processed_data)))
  processed_data
}

#' Download and process ERA5 data for a point location
#'
#' @param request_id Unique identifier for the data request.
#' @param variables List of ERA5 variables to download.
#' @param start_date Start date in "YYYY-MM-DD" format.
#' @param end_date End date in "YYYY-MM-DD" format.
#' @param lat Latitude of the point location.
#' @param lon Longitude of the point location.
#' @param dataset_type Type of dataset ("single" or "pressure").
#' @param pressure_levels Pressure levels for pressure dataset.
#' @param frequency Temporal frequency ("hourly", "daily", "monthly").
#' @param save_raw If TRUE, save the raw downloaded files.
#' @param output_dir Directory for the saved files (default: tempdir()).
#' @param use_cache If TRUE, use cached data when it is available (default: TRUE).
#' @param convert_units If TRUE, convert units to user-friendly formats (default: TRUE).
#'   When TRUE, the function returns temperature variables in Celsius (converted from Kelvin).
#'   It returns precipitation variables in mm (converted from meters).
#' @param accumulation For accumulated variables (precipitation, evaporation,
#'   radiation) at daily or coarser frequency: `"total"` (default, the sum over
#'   each period) or `"daily_mean"` (the mean daily amount, for example mm/day).
#' @param verbose If TRUE, print detailed progress messages.
#' @param use_timeseries_api If TRUE, use the CDS time-series endpoint. This
#'   endpoint gives hourly single-level data for a point directly, which is much
#'   faster than a subset of a gridded download; daily and weekly data aggregate
#'   it. The default is NA: use the endpoint for hourly, daily and weekly
#'   single-level requests. Set FALSE to always use the gridded download. If the
#'   endpoint is not available, the function uses the gridded download.
#' @param source Data source. `"cds"` is the Copernicus Climate Data Store.
#'   `"aws_s3"` is the public `nsf-ncar-era5` mirror, which needs no
#'   credentials and holds single-level analysis variables at 0.25 degrees.
#'   `"auto"` (default) uses the mirror for requests it can serve when there
#'   are no CDS credentials or the request is short or gridded hourly to
#'   weekly data. It also uses the mirror if the CDS queue is full.
#' @param ... Arguments passed to the main function (used by aliases).
#'
#' @return data.frame with processed climate data. When `convert_units = TRUE`:
#'   \itemize{
#'     \item Temperature variables (e.g., 2m_temperature): Celsius
#'     \item Precipitation variables (e.g., total_precipitation): mm
#'     \item Other variables: original ERA5 units
#'   }
#'   A day runs from 01:00 to 00:00 UTC of the next day for totals, maxima and
#'   minima, and from 00:00 to 23:00 for other variables, as in ECMWF's daily
#'   statistics.
#' @export
#' @examplesIf interactive()
#' setup_cds_credentials(key = "your-cds-api-key")
#'
#' data <- era5ify_point(
#'   request_id = "my_request",
#'   variables = c("2m_temperature", "total_precipitation"),
#'   start_date = "2023-01-01",
#'   end_date = "2023-01-31",
#'   lat = 40.7128,
#'   lon = -74.0060
#' )
#' # Temperature is in Celsius. Precipitation is in mm.
era5ify_point <- function(request_id, variables, start_date, end_date, lat, lon,
                          dataset_type = "single", pressure_levels = NULL,
                          frequency = "hourly", save_raw = FALSE, output_dir = tempdir(),
                          use_cache = TRUE, convert_units = TRUE,
                          accumulation = "total", verbose = FALSE,
                          use_timeseries_api = NA, source = c("auto", "cds", "aws_s3")) {
  .check_accumulation(accumulation)
  source <- match.arg(source)
  if (lat < -90 || lat > 90) stop("Latitude must be between -90 and 90 degrees")
  if (lon < -180 || lon > 180) stop("Longitude must be between -180 and 180 degrees")

  validated <- validate_era5_inputs(dataset_type, variables, start_date, end_date)

  # hourly single-level data of one cell; monthly data come from monthly means
  supported <- source != "aws_s3" && validated$dataset_type == "single" &&
    frequency %in% c("hourly", "daily", "weekly")
  if (is.na(x = use_timeseries_api)) {
    chosen <- .resolve_era5_source(
      source, variables, validated$dataset_type, 0.25, frequency,
      validated$start_dt, validated$end_dt,
      is_point = TRUE
    )
    use_timeseries_api <- supported && chosen$source == "cds"
  }
  if (isTRUE(x = use_timeseries_api)) {
    if (!supported) {
      stop("use_timeseries_api needs source = 'cds' or 'auto', dataset_type = 'single' and an hourly, daily or weekly frequency")
    }
    message("The package uses the CDS time-series endpoint")
    shift <- .needs_shift("hourly", frequency, variables)
    timeseries_data <- tryCatch(
      .to_period_start(.era5_point_series(
        variables, validated$start_dt, validated$end_dt + shift, lat, lon,
        use_cache = use_cache, output_dir = output_dir, verbose = verbose
      ), validated$start_dt, validated$end_dt, shift),
      error = function(e) {
        if (inherits(e, "cds_auth_error")) stop(e)
        if (.is_cds_auth_error(conditionMessage(e))) {
          .stop_cds_auth_failed()
        }
        message(sprintf(
          fmt = "The time-series endpoint is not available (%s). The package uses the gridded download.",
          conditionMessage(e)
        ))
        NULL
      }
    )
    if (!is.null(x = timeseries_data)) {
      return(era5_grid_output(timeseries_data, frequency, convert_units, accumulation))
    }
  }

  message("The ERA5 data download for the point location starts")
  message(sprintf(fmt = "Request ID: %s", request_id))
  message(sprintf(fmt = "Target point: (%s, %s)", lat, lon))

  result <- download_era5_data(
    validated$dataset_type, variables, validated$start_dt, validated$end_dt,
    .point_area(lat, lon), 0.25, frequency, output_dir, request_id, pressure_levels,
    save_raw, use_cache, verbose,
    source = source
  )
  processed_data <- .nearest_cell(result$data, lat, lon)
  processed_data <- era5_grid_output(processed_data, frequency, convert_units, accumulation)

  message("The package processed all the data.")
  message(sprintf(fmt = "Final dataset: %s data points", nrow(x = processed_data)))
  processed_data
}

# The 2 x 2 cells of the 0.25 degree grid around a point, as Python's era5ify_point()
.point_area <- function(lat, lon) {
  s <- min(floor(lat * 4) / 4, 89.75)
  w <- min(floor(lon * 4) / 4, 179.75)
  c(s + 0.25, w, s, w + 0.25)
}

# rows of the cell nearest to (lat, lon); a tie goes to the lowest latitude, then longitude
.nearest_cell <- function(data, lat, lon) {
  cells <- unique(data[c("latitude", "longitude")])
  cells <- cells[order(cells$latitude, cells$longitude), , drop = FALSE]
  best <- cells[which.min((cells$latitude - lat)^2 + (cells$longitude - lon)^2), ]
  message(sprintf(fmt = "Point extraction: nearest grid point at (%s, %s)", best$latitude, best$longitude))
  out <- data[data$latitude == best$latitude & data$longitude == best$longitude, , drop = FALSE]
  rownames(out) <- NULL
  out
}

# unconverted, so one entry serves both convert_units settings; shared with Python
.era5_point_series <- function(variables, start_dt, end_dt, lat, lon, use_cache = TRUE,
                               output_dir = tempdir(), verbose = FALSE) {
  key <- .source_cache_key(list(
    source = "era5", kind = "timeseries", variables = sort(variables, method = "radix"),
    start = format(as.Date(start_dt), "%Y-%m-%d"), end = format(as.Date(end_dt), "%Y-%m-%d"),
    latitude = lat, longitude = lon
  ))
  if (isTRUE(use_cache)) {
    cached <- .load_cached_frame(key)
    if (!is.null(cached)) {
      message("The package uses the cached ERA5 time series")
      return(cached)
    }
  }
  series <- era5_grid_output(
    download_era5_timeseries(variables, start_dt, end_dt, lat, lon,
      output_dir = output_dir, verbose = verbose
    ),
    "hourly",
    convert_units = FALSE
  )
  if (isTRUE(use_cache)) .save_cached_frame(key, series)
  series
}
