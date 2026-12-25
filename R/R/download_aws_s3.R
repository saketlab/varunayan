# ERA5 single-level hourly data from the public s3://nsf-ncar-era5 bucket

.AWS_S3_ERA5_BASE <- "https://nsf-ncar-era5.s3.amazonaws.com"

# CDS name -> GRIB code, filename token, NetCDF variable, CDS output column
.AWS_S3_SINGLE_VARS <- list(
  "2m_temperature"                = c(code = "167", short = "2t", nc_var = "VAR_2T", out = "t2m"),
  "2m_dewpoint_temperature"       = c(code = "168", short = "2d", nc_var = "VAR_2D", out = "d2m"),
  "surface_pressure"              = c(code = "134", short = "sp", nc_var = "SP", out = "sp"),
  "mean_sea_level_pressure"       = c(code = "151", short = "msl", nc_var = "MSL", out = "msl"),
  "10m_u_component_of_wind"       = c(code = "165", short = "10u", nc_var = "VAR_10U", out = "u10"),
  "10m_v_component_of_wind"       = c(code = "166", short = "10v", nc_var = "VAR_10V", out = "v10"),
  "skin_temperature"              = c(code = "235", short = "skt", nc_var = "SKT", out = "skt"),
  "total_cloud_cover"             = c(code = "164", short = "tcc", nc_var = "TCC", out = "tcc"),
  "low_cloud_cover"               = c(code = "186", short = "lcc", nc_var = "LCC", out = "lcc"),
  "medium_cloud_cover"            = c(code = "187", short = "mcc", nc_var = "MCC", out = "mcc"),
  "high_cloud_cover"              = c(code = "188", short = "hcc", nc_var = "HCC", out = "hcc"),
  "snow_depth"                    = c(code = "141", short = "sd", nc_var = "SD", out = "sd"),
  "snow_density"                  = c(code = "033", short = "rsn", nc_var = "RSN", out = "rsn"),
  "soil_temperature_level_1"      = c(code = "139", short = "stl1", nc_var = "STL1", out = "stl1"),
  "soil_temperature_level_2"      = c(code = "170", short = "stl2", nc_var = "STL2", out = "stl2"),
  "soil_temperature_level_3"      = c(code = "183", short = "stl3", nc_var = "STL3", out = "stl3"),
  "soil_temperature_level_4"      = c(code = "236", short = "stl4", nc_var = "STL4", out = "stl4"),
  "volumetric_soil_water_layer_1" = c(code = "039", short = "swvl1", nc_var = "SWVL1", out = "swvl1"),
  "volumetric_soil_water_layer_2" = c(code = "040", short = "swvl2", nc_var = "SWVL2", out = "swvl2"),
  "volumetric_soil_water_layer_3" = c(code = "041", short = "swvl3", nc_var = "SWVL3", out = "swvl3"),
  "volumetric_soil_water_layer_4" = c(code = "042", short = "swvl4", nc_var = "SWVL4", out = "swvl4")
)

.aws_s3_era5_url <- function(variable, month) {
  spec <- .AWS_S3_SINGLE_VARS[[variable]]
  ym <- format(month, "%Y%m")
  sprintf(
    "%s/e5.oper.an.sfc/%s/e5.oper.an.sfc.128_%s_%s.ll025sc.%s0100_%s%d23.nc",
    .AWS_S3_ERA5_BASE, ym, spec[["code"]], spec[["short"]], ym, ym, lubridate::days_in_month(month)
  )
}

.aws_s3_url_exists <- function(url) {
  tryCatch(httr::status_code(httr::HEAD(url, httr::timeout(5))) == 200L, error = function(e) FALSE)
}

.aws_s3_unsupported <- function(variables, dataset_type, resolution) {
  if (tolower(dataset_type) != "single") {
    return("source = 'aws_s3' only supports dataset_type = 'single'")
  }
  if (resolution != 0.25) {
    return(sprintf("source = 'aws_s3' only supports resolution = 0.25 (got %s)", resolution))
  }
  missing <- setdiff(variables, names(.AWS_S3_SINGLE_VARS))
  if (length(missing)) paste("source = 'aws_s3' does not have:", paste(missing, collapse = ", "))
}

# why S3 cannot serve a request, or NULL if it can; as Python's aws_s3_refusal()
.aws_s3_refusal <- function(variables, dataset_type, resolution, end_dt) {
  reason <- .aws_s3_unsupported(variables, dataset_type, resolution)
  if (!is.null(reason)) {
    return(reason)
  }
  # newer months can be missing from the bucket
  recent <- as.numeric(Sys.Date() - end_dt) <= 120
  if (recent && !.aws_s3_url_exists(.aws_s3_era5_url(variables[[1L]], end_dt))) {
    paste(format(end_dt, "%Y-%m"), "is not on S3 yet")
  }
}

# as Python's resolve_era5_source()
.resolve_era5_source <- function(source, variables, dataset_type, resolution, frequency,
                                 start_dt, end_dt, is_point = FALSE) {
  if (source == "aws_s3") {
    reason <- .aws_s3_unsupported(variables, dataset_type, resolution)
    if (!is.null(reason)) stop(reason, ". Use source = 'cds'.", call. = FALSE)
  }
  if (source != "auto") {
    return(list(source = source, reason = "requested"))
  }

  cds_is_faster <- if (frequency %in% c("monthly", "yearly")) {
    12L * (.year(end_dt) - .year(start_dt)) + .month(end_dt) - .month(start_dt) + 1L > 3L
  } else {
    is_point && as.numeric(end_dt - start_dt) >= 31
  }
  has_creds <- isTRUE(tryCatch(get_cds_credentials(silent = TRUE), error = function(e) FALSE))
  if (has_creds && cds_is_faster) {
    return(list(source = "cds", reason = "CDS is faster for this request"))
  }
  refusal <- .aws_s3_refusal(variables, dataset_type, resolution, end_dt)
  if (!is.null(refusal)) {
    return(list(source = "cds", reason = refusal))
  }
  list(
    source = "aws_s3",
    reason = if (has_creds) "S3 is faster for this request" else "no CDS credentials found"
  )
}

# monthly and yearly data take whole months; as Python's _aws_s3_chunks()
.aws_s3_chunks <- function(start_dt, end_dt, frequency, variables) {
  whole <- frequency %in% c("monthly", "yearly")
  first <- seq(as.Date(format(start_dt, "%Y-%m-01")), end_dt, by = "month")
  lapply(seq_along(first), function(i) {
    last <- first[i] + unname(lubridate::days_in_month(first[i])) - 1L
    list(
      variables = variables, product = "aws_s3", shift = FALSE,
      start = if (whole) first[i] else max(first[i], start_dt),
      end = if (whole) last else min(last, end_dt)
    )
  })
}

# hourly array (longitude, latitude, time); start and end lie in one month
.aws_s3_read <- function(path, nc_var, start, end, area) {
  opts <- c(
    GDAL_HTTP_MULTIRANGE = "YES", GDAL_HTTP_MERGE_CONSECUTIVE_RANGES = "YES",
    GDAL_DISABLE_READDIR_ON_OPEN = "EMPTY_DIR", GDAL_HTTP_MAX_RETRY = "4", GDAL_HTTP_RETRY_DELAY = "2"
  )
  old <- Sys.getenv(names(opts), unset = NA, names = TRUE)
  on.exit({
    Sys.unsetenv(names(old))
    if (!all(is.na(old))) do.call(Sys.setenv, as.list(old[!is.na(old)]))
  })
  do.call(Sys.setenv, as.list(opts))

  if (grepl("^https?://", path)) path <- paste0("/vsicurl/", path)
  r <- terra::rast(sprintf('NETCDF:"%s":%s', path, nc_var))
  day <- as.integer(format(c(start, end), "%d"))
  hours <- seq((day[1] - 1L) * 24L + 1L, day[2] * 24L)
  if (terra::nlyr(r) < max(hours)) stop(path, " has only ", terra::nlyr(r), " hours", call. = FALSE)
  r <- r[[hours]]

  lat <- round(terra::yFromRow(r, seq_len(nrow(r))), 4)
  lon <- round(terra::xFromCol(r, seq_len(ncol(r))), 4)
  # a box from -180 has the 180 degree column at its west edge
  lon <- ifelse(lon > area[[4]] | (area[[2]] == -180 & lon == 180), lon - 360, lon)
  rows <- which(lat >= area[[3]] & lat <= area[[1]])
  cols <- which(lon >= area[[2]] & lon <= area[[4]])
  # a box across 0 degrees has two runs of columns
  runs <- split(cols, cumsum(c(1L, diff(cols) != 1L)))
  terra::readStart(r)
  on.exit(terra::readStop(r), add = TRUE, after = FALSE)
  parts <- lapply(runs, function(x) {
    # after a failed read, GDAL warns and returns garbage
    values <- tryCatch(
      terra::readValues(r, rows[1], length(rows), x[1], length(x), mat = TRUE),
      warning = function(w) stop("Cannot read ", path, ": ", conditionMessage(w), call. = FALSE)
    )
    array(values, c(length(x), length(rows), length(hours)))
  })
  values <- array(NA_real_, c(length(cols), length(rows), length(hours)))
  for (i in seq_along(runs)) values[match(runs[[i]], cols), , ] <- parts[[i]]
  by_lon <- order(lon[cols])
  list(values = values[by_lon, , , drop = FALSE], lon = lon[cols][by_lon], lat = lat[rows])
}

# the layout Python's aws_s3._save() writes
.aws_s3_write <- function(x, name, start, file) {
  times <- as.numeric(as.POSIXct(format(start), tz = "UTC")) + 3600 * (seq_len(dim(x$values)[3]) - 1)
  dims <- list(
    ncdf4::ncdim_def("longitude", "degrees_east", x$lon),
    ncdf4::ncdim_def("latitude", "degrees_north", x$lat),
    ncdf4::ncdim_def("valid_time", "seconds since 1970-01-01", times)
  )
  var <- ncdf4::ncvar_def(name, "", dims, 9.999e20, prec = "float", compression = 4)
  nc <- ncdf4::nc_create(file, var, force_v4 = TRUE)
  on.exit(ncdf4::nc_close(nc))
  ncdf4::ncvar_put(nc, var, x$values)
}

# the same key in Python
.aws_s3_key <- function(variable, start, end, area) {
  .source_cache_key(list(
    source = "era5", kind = "aws_s3", variable = variable,
    start = format(start, "%Y-%m-%d"), end = format(end, "%Y-%m-%d"), area = as.numeric(area)
  ))
}

# one NetCDF file per variable; start_dt and end_dt lie in one month
download_era5_aws_s3 <- function(variables, start_dt, end_dt, area, output_dir = tempdir(),
                                 use_cache = TRUE, verbose = FALSE) {
  vapply(variables, function(v) {
    key <- .aws_s3_key(v, start_dt, end_dt, area)
    cached <- if (use_cache) check_cache(key)
    if (!is.null(cached)) {
      return(cached)
    }
    if (verbose) message(sprintf("Reading %s from AWS S3: %s to %s", v, start_dt, end_dt))
    spec <- .AWS_S3_SINGLE_VARS[[v]]
    x <- .aws_s3_read(.aws_s3_era5_url(v, start_dt), spec[["nc_var"]], start_dt, end_dt, area)
    file <- file.path(output_dir, paste0(key, ".nc"))
    .aws_s3_write(x, spec[["out"]], start_dt, file)
    (if (use_cache) .cache_download(file, key)) %||% file
  }, "", USE.NAMES = FALSE)
}

# every S3 variable is a mean, so averaging in two steps gives the same result
.aws_s3_means <- function(file, frequency) {
  nc <- ncdf4::nc_open(file)
  on.exit(ncdf4::nc_close(nc))
  name <- names(nc$var)[1]
  dims <- nc$dim
  hours <- dims$valid_time$len
  values <- matrix(ncdf4::ncvar_get(nc, name, collapse_degen = FALSE), ncol = hours)
  steps <- split(seq_len(hours), if (frequency %in% c("daily", "weekly")) (seq_len(hours) - 1L) %/% 24L else 1L)
  times <- as.POSIXct(dims$valid_time$vals[vapply(steps, `[`, 1L, 1L)], origin = "1970-01-01", tz = "UTC")
  grid <- expand.grid(longitude = as.numeric(dims$longitude$vals), latitude = as.numeric(dims$latitude$vals))
  data <- data.frame(
    datetime = rep(times, each = nrow(grid)), latitude = grid$latitude, longitude = grid$longitude,
    variable = name,
    value = unlist(lapply(steps, function(s) rowMeans(values[, s, drop = FALSE], na.rm = TRUE)), use.names = FALSE)
  )
  data[!is.na(data$value), , drop = FALSE]
}
