#' Download ERA5 data for a point with the CDS time-series endpoint
#'
#' This function gets `reanalysis-era5-single-levels-timeseries`. This endpoint
#' gives the data for one location directly. It does not return gridded fields
#' that you must subset. For long hourly requests at one point, this function is
#' much faster than `download_era5_single()`. That function has a field-retrieval
#' cost for each timestep.
#'
#' @param variables Character vector of ERA5 variable names.
#' @param start_date Start date (Date or "YYYY-MM-DD").
#' @param end_date End date (Date or "YYYY-MM-DD").
#' @param lat Latitude of the point location.
#' @param lon Longitude of the point location.
#' @param output_dir Directory for the saved files (default: tempdir()).
#' @param timeout Number of seconds to wait for the request before the function stops.
#' @param verbose If TRUE, print detailed progress messages.
#' @return data.frame with the datetime, latitude and longitude (of the grid
#'   cell), variable, and value columns. The values are in the original ERA5 units.
#' @keywords internal
download_era5_timeseries <- function(variables, start_date, end_date, lat, lon,
                                     output_dir = tempdir(), timeout = 1800,
                                     verbose = FALSE) {
  .require_cds_credentials()
  output_dir <- ensure_output_dir(output_dir)

  request <- list(
    dataset_short_name = "reanalysis-era5-single-levels-timeseries",
    variable = as.list(x = variables),
    location = list(latitude = lat, longitude = lon),
    date = list(sprintf(
      fmt = "%s/%s",
      format(x = as.Date(x = start_date)), format(x = as.Date(x = end_date))
    )),
    data_format = "csv",
    target = basename(tempfile("era5_ts_", fileext = ".zip"))
  )

  if (verbose) {
    message(sprintf(fmt = "The package sends a time-series request for (%s, %s)", lat, lon))
  }

  zip_file <- .wf_fetch(request, path = output_dir, timeout = timeout)
  extract_dir <- tempfile("era5_ts_", tmpdir = output_dir)
  dir.create(path = extract_dir, showWarnings = FALSE, recursive = TRUE)
  utils::unzip(zip_file, exdir = extract_dir)
  csv_file <- list.files(path = extract_dir, pattern = "\\.csv$", full.names = TRUE)[1]
  if (is.na(x = csv_file)) {
    stop("The CDS time-series response does not contain a CSV file")
  }
  raw <- utils::read.csv(csv_file, stringsAsFactors = FALSE)
  unlink(c(zip_file, extract_dir), recursive = TRUE)

  time_col <- intersect(x = c("valid_time", "time", "date"), y = names(x = raw))[1]
  value_cols <- setdiff(x = names(x = raw), y = c(time_col, "latitude", "longitude"))
  # ERA5 starts at 1940-01-01 07:00 UTC; CDS returns empty values for earlier hours
  raw <- raw[rowSums(!is.na(raw[value_cols])) > 0, , drop = FALSE]
  # the grid cell's coordinates, as Python keeps them
  cell_lat <- if ("latitude" %in% names(raw)) raw$latitude else rep(lat, nrow(raw))
  cell_lon <- if ("longitude" %in% names(raw)) raw$longitude else rep(lon, nrow(raw))

  do.call(rbind, lapply(value_cols, function(v) {
    data.frame(
      datetime = as.POSIXct(x = raw[[time_col]], tz = "UTC"),
      latitude = cell_lat,
      longitude = cell_lon,
      variable = v,
      value = suppressWarnings(as.numeric(x = raw[[v]])),
      stringsAsFactors = FALSE
    )
  }))
}
