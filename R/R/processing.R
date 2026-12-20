#' Extract data from a NetCDF file into a data.frame
#'
#' This function uses ncdf4 to read the file quickly. If ncdf4 fails, it uses stars.
#'
#' @param netcdf_file Path to the NetCDF file, as a character string
#' @return data.frame with processed climate data
process_netcdf_to_dataframe <- function(netcdf_file) {
  if (!file.exists(netcdf_file)) stop("Cannot find the NetCDF file: ", netcdf_file)

  message(sprintf(fmt = "NetCDF file in process: %s", basename(path = netcdf_file)))

  start_time_total <- Sys.time()

  start_time <- Sys.time()
  df <- tryCatch(
    .read_ncdf4_fast(netcdf_file),
    error = function(e) {
      message(sprintf(fmt = "The fast ncdf4 read failed (%s). The function will use stars.", e$message))
      .read_ncdf_stars_fallback(netcdf_file)
    }
  )
  elapsed <- as.numeric(x = difftime(Sys.time(), start_time, units = "secs"))
  message(sprintf(fmt = "[TIMER] NetCDF read: %ss", round(elapsed, 2)))

  df <- df[complete.cases(... = df), ]

  total_elapsed <- as.numeric(x = difftime(Sys.time(), start_time_total, units = "secs"))
  message(sprintf(fmt = "The NetCDF process is complete. The process extracted %s data points.", nrow(x = df)))
  message(sprintf(fmt = "[TIMER] Total NetCDF process: %ss", round(total_elapsed, 2)))

  df
}

#' Fast NetCDF reader with ncdf4 + data.table
#' @param netcdf_file Path to NetCDF file
#' @return data.frame in long format (datetime, latitude, longitude, variable, value)
#' @keywords internal
.read_ncdf4_fast <- function(netcdf_file) {
  nc <- ncdf4::nc_open(netcdf_file)
  on.exit(ncdf4::nc_close(nc), add = TRUE)

  dim_names <- names(nc$dim)
  lat_name <- intersect(c("latitude", "lat"), dim_names)[1]
  lon_name <- intersect(c("longitude", "lon"), dim_names)[1]
  time_name <- intersect(c("valid_time", "time"), dim_names)[1]

  if (is.na(lat_name) || is.na(lon_name)) {
    stop("Cannot find the latitude/longitude dimensions")
  }

  data_vars <- setdiff(names(nc$var), c(.NC_METADATA_VARS, lat_name, lon_name, time_name))
  if (length(data_vars) == 0) stop("Cannot find data variables in the NetCDF file")

  # expand.grid agrees with the column-major dimension order of ncvar_get
  dims <- vapply(nc$var[[data_vars[1]]]$dim, `[[`, "", "name")
  axes <- lapply(dims, function(d) if (identical(d, time_name)) seq_along(nc$dim[[d]]$vals) else nc$dim[[d]]$vals)
  names(axes) <- dims
  grid_dt <- data.table::as.data.table(expand.grid(axes, KEEP.OUT.ATTRS = FALSE))
  data.table::setnames(grid_dt, c(lat_name, lon_name), c("latitude", "longitude"))
  if (!is.na(time_name) && time_name %in% dims) {
    times <- .parse_nc_time(nc$dim[[time_name]]$vals, nc$dim[[time_name]]$units)
    data.table::set(grid_dt, j = "datetime", value = times[grid_dt[[time_name]]])
    grid_dt[, (time_name) := NULL]
  } else {
    grid_dt[, datetime := as.POSIXct("2023-01-01 12:00:00", tz = "UTC")]
  }
  if ("level" %in% names(grid_dt)) data.table::setnames(grid_dt, "level", "pressure_level")

  for (var in data_vars) {
    var_data <- ncdf4::ncvar_get(nc, var)
    if (length(var_data) != nrow(grid_dt)) stop("The variables of ", basename(netcdf_file), " have different dimensions")
    data.table::set(grid_dt, j = var, value = as.vector(var_data))
  }

  df <- data.table::melt(
    grid_dt,
    id.vars = setdiff(names(grid_dt), data_vars),
    measure.vars = data_vars,
    variable.name = "variable",
    value.name = "value",
    variable.factor = FALSE
  )

  base_cols <- c("datetime", "latitude", "longitude", "variable", "value")
  other_cols <- setdiff(names(df), base_cols)
  data.table::setcolorder(df, c(base_cols, other_cols))

  as.data.frame(df)
}

#' Parse numeric time values from a NetCDF file
#' @param time_vals Numeric time values
#' @param time_units Character string from the units attribute of the NetCDF time
#'   dimension (for example, "seconds since 1970-01-01", "hours since 1900-01-01")
#' @return POSIXct vector
#' @keywords internal
.parse_nc_time <- function(time_vals, time_units = NULL) {
  if (!is.null(time_units) && grepl("since", time_units, ignore.case = TRUE)) {
    parts <- strsplit(time_units, "\\s+since\\s+", perl = TRUE)[[1]]
    if (length(parts) == 2) {
      unit_str <- tolower(trimws(parts[1]))
      origin_date <- sub("\\s.*", "", trimws(parts[2]))

      mult <- switch(unit_str,
        "seconds" = 1,
        "minutes" = 60,
        "hours"   = 3600,
        "days"    = 86400,
        NULL
      )

      if (!is.null(mult)) {
        result <- tryCatch(
          as.POSIXct(time_vals * mult, origin = origin_date, tz = "UTC"),
          error = function(e) NULL
        )
        if (!is.null(result) && all(is.finite(result))) {
          return(result)
        }
      }
    }
  }

  for (spec in list(
    list(mult = 1, origin = "1970-01-01"),
    list(mult = 3600, origin = "1900-01-01"),
    list(mult = 3600, origin = "1979-01-01"),
    list(mult = 86400, origin = "1900-01-01")
  )) {
    result <- tryCatch(
      as.POSIXct(time_vals * spec$mult, origin = spec$origin, tz = "UTC"),
      error = function(e) NULL
    )
    if (!is.null(result) && all(is.finite(result)) &&
      all(result > as.POSIXct("1800-01-01", tz = "UTC")) &&
      all(result < as.POSIXct("2100-01-01", tz = "UTC"))) {
      return(result)
    }
  }

  warning("The function uses sequential dates as a fallback", call. = FALSE)
  n_times <- length(unique(time_vals))
  seq(as.POSIXct("2023-01-01", tz = "UTC"),
    by = "day",
    length.out = n_times
  )[as.numeric(as.factor(time_vals))]
}

#' NetCDF reader with stars (fallback for non-standard files)
#' @param netcdf_file Path to NetCDF file
#' @return data.frame in long format
#' @keywords internal
.read_ncdf_stars_fallback <- function(netcdf_file) {
  nc_vars <- tryCatch(
    {
      nc_tmp <- ncdf4::nc_open(netcdf_file)
      tryCatch(
        setdiff(names(nc_tmp$var), .NC_METADATA_VARS),
        finally = ncdf4::nc_close(nc_tmp)
      )
    },
    error = function(e) NULL
  )

  nc_data <- tryCatch(
    if (!is.null(nc_vars) && length(nc_vars) > 0) {
      read_ncdf(netcdf_file, var = nc_vars)
    } else {
      read_ncdf(netcdf_file)
    },
    error = function(e) {
      if (grepl(pattern = "cannot convert.*into seconds", e$message)) {
        tryCatch(
          read_ncdf(netcdf_file, proxy = FALSE, make_time = FALSE),
          error = function(e2) .read_ncdf4_fast(netcdf_file)
        )
      } else {
        stop(e)
      }
    }
  )

  df <- as.data.frame(nc_data)
  names(df) <- gsub(pattern = "\\.", replacement = "_", names(df))

  name_map <- c(
    x = "longitude", y = "latitude", time = "datetime",
    lon = "longitude", lat = "latitude"
  )
  for (old in names(name_map)) {
    if (old %in% names(df)) names(df)[names(df) == old] <- name_map[old]
  }

  if (!"datetime" %in% names(df)) {
    time_cols <- names(df)[grepl(pattern = "time|valid_time", names(df), ignore.case = TRUE)]
    if (length(x = time_cols) > 0) {
      names(df)[names(df) == time_cols[1]] <- "datetime"
    }
  }

  if ("datetime" %in% names(df) && is.numeric(df$datetime)) {
    df$datetime <- .parse_nc_time(df$datetime)
  }

  if ("level" %in% names(df)) names(df)[names(df) == "level"] <- "pressure_level"
  id_cols <- intersect(c("datetime", "latitude", "longitude", "pressure_level"), names(df))
  var_cols <- setdiff(x = names(x = df), y = id_cols)

  if (length(x = var_cols) > 1) {
    DT <- data.table::as.data.table(df)
    df <- as.data.frame(data.table::melt(
      DT,
      id.vars = id_cols,
      measure.vars = var_cols,
      variable.name = "variable",
      value.name = "value",
      variable.factor = FALSE
    ))
  } else if (length(x = var_cols) == 1) {
    df$variable <- var_cols[1]
    names(df)[names(df) == var_cols[1]] <- "value"
  }

  base_cols <- c("datetime", "latitude", "longitude", "variable", "value")
  if (all(base_cols %in% names(df))) {
    other_cols <- setdiff(names(df), base_cols)
    df <- df[, c(base_cols, other_cols), drop = FALSE]
  }

  df
}

#' Filter data.frame by GeoJSON polygon
#'
#' This function does a test of only the unique (lat, lon) coordinates against
#' the polygon. Then it joins the result to the full dataset with a data.table
#' keyed semi-join.
#'
#' @param df data.frame with latitude and longitude columns
#' @param geojson_file Character string path to GeoJSON file, or an sf object
#'   already read from it
#' @return data.frame with spatially filtered data
filter_dataframe_by_geojson <- function(df, geojson_file) {
  start_time <- Sys.time()
  n_before <- nrow(x = df)
  message(sprintf(fmt = "The spatial filter starts (%s points)...", n_before))

  step_start <- Sys.time()
  geojson_sf <- if (inherits(geojson_file, "sf")) {
    geojson_file
  } else {
    if (!grepl(pattern = "^https?://", geojson_file) && !file.exists(geojson_file)) {
      stop("Cannot find the GeoJSON file: ", geojson_file)
    }
    st_read(geojson_file, quiet = TRUE)
  }
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  message(sprintf(fmt = "[TIMER] Load GeoJSON: %ss", round(elapsed, 3)))

  step_start <- Sys.time()
  if (is.na(st_crs(geojson_sf))) {
    geojson_sf <- st_set_crs(geojson_sf, 4326)
  }
  geojson_sf <- st_transform(geojson_sf, 4326)

  local_s2_off()

  geojson_sf <- st_make_valid(geojson_sf)

  geom_types <- unique(x = as.character(x = st_geometry_type(geojson_sf)))
  if ("GEOMETRYCOLLECTION" %in% geom_types) {
    geojson_sf <- st_collection_extract(geojson_sf, "POLYGON")
  }

  geojson_union <- st_union(geojson_sf)

  n_coords <- tryCatch(
    {
      coords <- st_coordinates(geojson_union)
      if (is.matrix(coords)) nrow(x = coords) else 0
    },
    error = function(e) length(x = st_geometry(geojson_union)) * 100
  )

  if (n_coords > 10000) {
    message(sprintf(fmt = "Simplification of the complex geometry (%s vertices)...", n_coords))
    geojson_union <- st_simplify(geojson_union, preserveTopology = TRUE, dTolerance = 0.01)
    n_coords_after <- tryCatch(
      {
        coords <- st_coordinates(geojson_union)
        if (is.matrix(coords)) nrow(x = coords) else 0
      },
      error = function(e) n_coords
    )
    message(sprintf(fmt = "The simplified geometry has %s vertices (%s%% of the original)", n_coords_after, round(100 * n_coords_after / n_coords, 1)))
  }

  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  message(sprintf(fmt = "[TIMER] Prepare boundary: %ss", round(elapsed, 3)))

  step_start <- Sys.time()
  bbox <- st_bbox(geojson_union)
  df <- df[df$latitude >= bbox["ymin"] & df$latitude <= bbox["ymax"] &
    df$longitude >= bbox["xmin"] & df$longitude <= bbox["xmax"], ]
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  message(sprintf(fmt = "Bbox filter: kept %s of %s points (%s%%)", nrow(x = df), n_before, round(100 * nrow(x = df) / n_before, 1)))
  message(sprintf(fmt = "[TIMER] Bbox filter: %ss", round(elapsed, 3)))

  if (nrow(x = df) == 0) {
    warning("No points are in the bounding box", call. = FALSE)
    return(df)
  }

  step_start <- Sys.time()
  unique_coords <- unique(df[, c("latitude", "longitude")])
  n_unique <- nrow(unique_coords)
  message(sprintf(fmt = "Test of %s unique coordinates (from %s rows)...", n_unique, nrow(x = df)))

  points_sf <- st_as_sf(unique_coords, coords = c("longitude", "latitude"), crs = 4326)

  inside <- st_intersects(points_sf, geojson_union, sparse = TRUE)
  inside_mask <- lengths(inside) > 0
  intersect_elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  message(sprintf(fmt = "[TIMER] Spatial test (%s unique pts): %ss (%s inside)", n_unique, round(intersect_elapsed, 3), sum(inside_mask)))

  inside_coords <- unique_coords[inside_mask, ]

  step_start <- Sys.time()
  dt_df <- data.table::as.data.table(df)
  dt_inside <- data.table::as.data.table(inside_coords)
  data.table::setkey(dt_df, latitude, longitude)
  data.table::setkey(dt_inside, latitude, longitude)
  filtered_df <- as.data.frame(dt_df[dt_inside, nomatch = NULL])
  join_elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  message(sprintf(fmt = "[TIMER] Semi-join back: %ss", round(join_elapsed, 3)))

  elapsed_time <- as.numeric(x = difftime(Sys.time(), start_time, units = "secs"))
  message(sprintf(fmt = "The spatial filter is complete in %ss: it kept %s of %s points (%s%%)", round(elapsed_time, 1), nrow(x = filtered_df), n_before, round(100 * nrow(x = filtered_df) / n_before, 1)))

  filtered_df
}

#' Aggregate data by temporal frequency
#'
#' @param data data.frame with datetime column
#' @param frequency Character string: "daily", "monthly", "yearly"
#' @param verbose Logical. If TRUE, the function prints progress messages
#' @return data.frame with temporally aggregated data
aggregate_by_frequency <- function(data, frequency, verbose = FALSE) {
  if (!"datetime" %in% names(data)) {
    warning("Cannot find a datetime column. The function returns the original data", call. = FALSE)
    return(data)
  }

  if (frequency == "hourly") {
    return(data)
  }

  if (verbose) {
    message("The temporal aggregation starts...")
    message(sprintf(fmt = "Input: %s data points", nrow(x = data)))
  }

  start_time_agg <- Sys.time()

  step_start <- Sys.time()
  DT <- as.data.table(data)
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  if (verbose) message(sprintf(fmt = "[TIMER] Convert to data.table: %ss", round(elapsed, 3)))

  step_start <- Sys.time()
  if (frequency == "monthly") {
    DT[, time_group := year(datetime) * 100L + month(datetime)]
  } else if (frequency == "yearly") {
    DT[, time_group := year(datetime)]
  } else {
    DT[, time_group := as.Date(x = datetime)]
  }
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  if (verbose) message(sprintf(fmt = "[TIMER] Create time groups: %ss", round(elapsed, 3)))

  step_start <- Sys.time()
  aggregated <- DT[, .(
    datetime = min(datetime),
    s = sum(value, na.rm = TRUE), mx = max(value, na.rm = TRUE),
    mn = min(value, na.rm = TRUE), avg = mean(value, na.rm = TRUE)
  ), by = .(time_group, latitude, longitude, variable)]
  vars <- unique(aggregated$variable)
  methods <- stats::setNames(vapply(vars, .aggregation_method, character(1)), vars)
  aggregated[, method := methods[variable]]
  # mean of an all-NA group is NaN, which flags it for every method
  aggregated[, value := fcase(
    is.nan(avg), NA_real_,
    method == "sum", as.numeric(s),
    method == "max", as.numeric(mx),
    method == "min", as.numeric(mn),
    default = avg
  )]
  aggregated[, c("time_group", "s", "mx", "mn", "avg", "method") := NULL]
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  if (verbose) message(sprintf(fmt = "[TIMER] data.table aggregation: %ss", round(elapsed, 3)))

  step_start <- Sys.time()
  setorder(aggregated, datetime, latitude, longitude, variable)
  elapsed <- as.numeric(x = difftime(Sys.time(), step_start, units = "secs"))
  if (verbose) message(sprintf(fmt = "[TIMER] Sort: %ss", round(elapsed, 3)))

  aggregated <- as.data.frame(aggregated)

  total_agg_time <- as.numeric(x = difftime(Sys.time(), start_time_agg, units = "secs"))
  if (verbose) {
    message("The temporal aggregation is complete")
    message(sprintf(fmt = "Output: %s data points (decrease of %s%%)", nrow(x = aggregated), round(100 * (1 - nrow(x = aggregated) / nrow(x = data)), 1)))
    message(sprintf(fmt = "[TIMER] Total aggregation time: %ss", round(total_agg_time, 2)))
  }

  aggregated
}

#' Combine NetCDF files into one data.frame
#'
#' @param netcdf_files Character vector of NetCDF file paths, or a list of
#'   data.frames already read from them
#' @param verbose Logical. If TRUE, the function prints progress messages
#' @return data.frame with combined data from all files, without duplicate rows
combine_netcdf_files <- function(netcdf_files, verbose = FALSE) {
  if (is.character(netcdf_files)) {
    netcdf_files <- netcdf_files[file.exists(netcdf_files)]
    if (length(x = netcdf_files) == 0) stop("Cannot find valid NetCDF files")
    if (verbose) message(sprintf(fmt = "Combination of %s NetCDF files...", length(x = netcdf_files)))
    netcdf_files <- lapply(netcdf_files, process_netcdf_to_dataframe)
  }
  combined <- unique(data.table::rbindlist(netcdf_files, use.names = TRUE, fill = TRUE))
  keys <- intersect(c("datetime", "latitude", "longitude", "pressure_level", "variable"), names(combined))
  if (length(keys)) data.table::setorderv(combined, keys)
  message(sprintf(fmt = "Combined data: %s total data points", nrow(x = combined)))
  as.data.frame(combined)
}
