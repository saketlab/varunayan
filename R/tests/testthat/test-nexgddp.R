make_synthetic_nexgddp_nc <- function(path,
                                      variable = "tas",
                                      year = 2050L,
                                      n_days = 365L,
                                      base_val = 303.15,
                                      lats = c(18.125, 18.375, 18.625, 18.875, 19.125, 19.375),
                                      lons = c(72.125, 72.375, 72.625, 72.875, 73.125),
                                      calendar = "noleap",
                                      days = seq_len(n_days)) {
  n_days <- length(days)
  lon_dim <- ncdf4::ncdim_def("lon", "degrees_east", lons)
  lat_dim <- ncdf4::ncdim_def("lat", "degrees_north", lats)
  time_dim <- ncdf4::ncdim_def(
    "time", sprintf("days since %04d-01-01 00:00:00", year),
    days - 0.5,
    unlim = FALSE, calendar = calendar
  )
  v_def <- ncdf4::ncvar_def(variable, "", list(lon_dim, lat_dim, time_dim), missval = 1e20, prec = "float")
  nc <- ncdf4::nc_create(path, v_def)
  on.exit(ncdf4::nc_close(nc), add = TRUE)

  arr <- array(base_val, dim = c(length(lons), length(lats), n_days))
  for (t_i in seq_len(n_days)) {
    arr[, , t_i] <- base_val + (t_i - 1) * 0.01
  }
  arr[1, 1, ] <- 1e20
  ncdf4::ncvar_put(nc, v_def, arr)
  path
}

test_that("NEX-GDDP-CMIP6 catalogs have expected structure and sizes", {
  vars <- list_nexgddp_variables()
  expect_s3_class(vars, "data.frame")
  expect_equal(nrow(vars), 9L)
  expect_true(all(c("tas", "tasmax", "tasmin", "pr", "hurs", "huss", "sfcWind", "rsds", "rlds") %in% vars$variable))

  scens <- list_nexgddp_scenarios()
  expect_s3_class(scens, "data.frame")
  expect_equal(nrow(scens), 5L)
  expect_equal(scens$scenario, c("historical", "ssp126", "ssp245", "ssp370", "ssp585"))

  mdls <- list_nexgddp_models()
  expect_s3_class(mdls, "data.frame")
  expect_equal(nrow(mdls), 35L)
  expect_true(all(c("ACCESS-CM2", "IITM-ESM", "GFDL-CM4_gr2", "UKESM1-0-LL") %in% mdls$model))
  g2 <- mdls[mdls$model == "GFDL-CM4_gr2", ]
  expect_equal(g2$file_model, "GFDL-CM4")
  expect_equal(g2$grid_label, "gr2")
})

test_that("NEX-GDDP-CMIP6 input validation normalizes aliases and catches errors", {
  parsed <- .validate_nexgddp_inputs(
    variables = c("TAS", "sfcwind"),
    scenario = "ssp2_4_5",
    model = "access-cm2",
    start_year = 2050, end_year = 2051,
    months = c(5, 6)
  )
  expect_equal(parsed$variables, c("tas", "sfcWind"))
  expect_equal(parsed$scenarios, "ssp245")
  expect_equal(parsed$models, "ACCESS-CM2")
  expect_equal(parsed$years, 2050:2051)
  expect_equal(parsed$months, 5:6)

  expect_error(.validate_nexgddp_inputs("bad_var", "ssp245", "ACCESS-CM2", 2050, 2050), "Unknown NEX-GDDP-CMIP6 variable")
  expect_error(.validate_nexgddp_inputs("tas", "ssp999", "ACCESS-CM2", 2050, 2050), "Unknown NEX-GDDP-CMIP6 scenario")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "NoSuchGCM", 2050, 2050), "Unknown NEX-GDDP-CMIP6 model")
  expect_error(.validate_nexgddp_inputs("tas", "historical", "ACCESS-CM2", 2010, 2020), "outside valid range")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "ACCESS-CM2", 2055, 2050), "must be <=")
  expect_error(.validate_nexgddp_inputs("tasmax", "ssp245", "IITM-ESM", 2050, 2050), "not available for model 'IITM-ESM'")
  expect_error(.validate_nexgddp_inputs("hurs", "ssp245", "BCC-CSM2-MR", 2050, 2050), "not available for model 'BCC-CSM2-MR'")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "HadGEM3-GC31-MM", 2050, 2050), "Scenario 'ssp245' is not available")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "ACCESS-CM2", 2050, 2050, frequency = "hourly"), "frequency")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "ACCESS-CM2", 2050, 2050, version = "v9.9"), "version")
  expect_error(.validate_nexgddp_inputs("tas", "ssp245", "ACCESS-CM2", 2050, 2050, months = c(0, 13)), "months")
})

test_that("NEX-GDDP calendar decoding supports 360-day, 365-day, and 366-day years", {
  cal360 <- .nexgddp_calendar_dates(2050L, 360L)
  expect_equal(length(cal360$date), 360L)
  expect_true("2050-02-30" %in% cal360$date)

  cal365 <- .nexgddp_calendar_dates(2050L, 365L)
  expect_equal(length(cal365$date), 365L)
  expect_false("2050-02-29" %in% cal365$date)

  cal366 <- .nexgddp_calendar_dates(2020L, 366L)
  expect_equal(length(cal366$date), 366L)
  expect_true("2020-02-29" %in% cal366$date)
})

test_that("NEX-GDDP dates come from the time axis when days are missing", {
  read_dates <- function(reader, calendar, days) {
    f <- withr::local_tempfile(fileext = ".nc")
    make_synthetic_nexgddp_nc(f, "tas", 2050L, calendar = calendar, days = days)
    unique(reader(f)$date)
  }
  local <- function(f) {
    .nexgddp_read_local_nc(f, "tas", "M", "ssp245", 2050L, 2:3, 19, 18.3, 73, 72.3)
  }
  gap <- read_dates(local, "noleap", setdiff(1:365, 32:41))
  expect_equal(gap[1], "2050-02-11")
  expect_equal(utils::tail(gap, 1), "2050-03-31")
  gap360 <- read_dates(local, "360_day", setdiff(1:360, 31:40))
  expect_equal(range(gap360), c("2050-02-11", "2050-03-30"))

  # terra's dates: in order when the calendar is readable, garbled for 360 days
  jan <- as.Date("2050-01-01") + setdiff(0:364, 31:40)
  expect_equal(.nexgddp_terra_dates(jan, 2050L)$date, format(jan))
  garbled <- as.Date("2050-01-01") + c(0:59, 58:357)
  expect_equal(.nexgddp_terra_dates(garbled, 2050L)$date[60], "2050-02-30")
  expect_error(.nexgddp_terra_dates(garbled[-1], 2050L), "without a time axis")
})

test_that("Local NetCDF extraction converts units, handles 360-day and prime-meridian crossing", {
  tmp_tas <- tempfile(fileext = ".nc")
  on.exit(unlink(tmp_tas), add = TRUE)
  make_synthetic_nexgddp_nc(tmp_tas, "tas", 2050L, 365L, base_val = 303.15)

  df_c <- .nexgddp_read_local_nc(
    tmp_tas, "tas", "ACCESS-CM2", "ssp245", 2050L, 5L,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0, convert_units = TRUE
  )
  df_k <- .nexgddp_read_local_nc(
    tmp_tas, "tas", "ACCESS-CM2", "ssp245", 2050L, 5L,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0, convert_units = FALSE
  )
  expect_equal(unique(df_c$month), 5L)
  expect_equal(length(unique(df_c$day)), 31L)
  expect_false(any(df_c$latitude == 18.125 & df_c$longitude == 72.125))
  expect_equal(df_k$value - df_c$value, rep(273.15, nrow(df_c)), tolerance = 1e-4)

  tmp_lon <- tempfile(fileext = ".nc")
  on.exit(unlink(tmp_lon), add = TRUE)
  make_synthetic_nexgddp_nc(
    tmp_lon, "pr", 2050L, 360L,
    base_val = 0.0001,
    lats = c(51.125, 51.375),
    lons = c(0.125, 0.375, 1.125, 358.875, 359.625, 359.875),
    calendar = "360_day"
  )
  df_pm <- .nexgddp_read_local_nc(
    tmp_lon, "pr", "UKESM1-0-LL", "ssp245", 2050L, 2L,
    north = 52.0, south = 51.0, east = 1.0, west = -1.0, convert_units = TRUE
  )
  expect_equal(length(unique(df_pm$day)), 30L)
  expect_true(all(c(-0.375, -0.125, 0.125, 0.375) %in% df_pm$longitude))
  expect_true(min(df_pm$value) > 8.0)
})

test_that("S3 version resolution prefers v2.0 for version = 'latest'", {
  xml_body <- paste0(
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
    "<IsTruncated>false</IsTruncated>",
    "<Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050.nc</Key></Contents>",
    "<Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050_v1.1.nc</Key></Contents>",
    "<Contents><Key>NEX-GDDP-CMIP6/ACCESS-CM2/ssp245/r1i1p1f1/tas/tas_day_ACCESS-CM2_ssp245_r1i1p1f1_gn_2050_v2.0.nc</Key></Contents>",
    "</ListBucketResult>"
  )
  rm(list = ls(envir = .nexgddp_s3_env), envir = .nexgddp_s3_env)
  local_mocked_bindings(
    GET = function(...) structure(list(status_code = 200L), class = "response"),
    stop_for_status = function(x) invisible(x),
    content = function(...) xml_body,
    .package = "httr"
  )
  res <- .nexgddp_resolve_s3_key("ACCESS-CM2", "ssp245", "tas", 2050L, version = "latest")
  expect_equal(res$version, "v2.0")
  expect_true(grepl("_2050_v2\\.0\\.nc$", res$key))

  res1 <- .nexgddp_resolve_s3_key("ACCESS-CM2", "ssp245", "tas", 2050L, version = "v1.0")
  expect_equal(res1$version, "v1.0")
  expect_true(grepl("_2050\\.nc$", res1$key))

  expect_error(.nexgddp_resolve_s3_key("ACCESS-CM2", "ssp245", "tas", 2050L, version = "v1.2"), "not found")
  rm(list = ls(envir = .nexgddp_s3_env), envir = .nexgddp_s3_env)
})

test_that("nexgddp_bbox, nexgddp_point, nexgddp_geojson, and aggregation work with mocked fetch", {
  tmp_tas <- tempfile(fileext = ".nc")
  on.exit(unlink(tmp_tas), add = TRUE)
  make_synthetic_nexgddp_nc(tmp_tas, "tas", 2050L, 365L, base_val = 303.15)

  local_mocked_bindings(
    .nexgddp_fetch_single_year = function(model, scenario, variable, year, months,
                                          north, south, east, west, version,
                                          convert_units, use_cache, timeout, retry_attempts) {
      .nexgddp_read_local_nc(
        tmp_tas, variable, model, scenario, year, months,
        north, south, east, west, convert_units
      )
    }
  )

  df_d <- nexgddp_bbox(
    "tas", "ssp245", "ACCESS-CM2", 2050, 2050,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0,
    months = 5:6, frequency = "daily", use_cache = FALSE
  )
  df_m <- nexgddp_bbox(
    "tas", "ssp245", "ACCESS-CM2", 2050, 2050,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0,
    months = 5:6, frequency = "monthly", use_cache = FALSE
  )
  df_y <- nexgddp_bbox(
    "tas", "ssp245", "ACCESS-CM2", 2050, 2050,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0,
    months = 5:6, frequency = "yearly", use_cache = FALSE
  )
  n_cells <- nrow(unique(df_d[, c("latitude", "longitude")]))
  expect_equal(nrow(df_m), 2L * n_cells)
  expect_equal(nrow(df_y), n_cells)

  df_pt <- nexgddp_point(
    "tas", "ssp245", "ACCESS-CM2", 2050, 2050,
    latitude = 19.08, longitude = 72.88, months = 5, use_cache = FALSE
  )
  expect_equal(nrow(unique(df_pt[, c("latitude", "longitude")])), 1L)
  expect_equal(df_pt$latitude[1], 19.125)
  expect_equal(df_pt$longitude[1], 72.875)

  gj <- tempfile(fileext = ".geojson")
  on.exit(unlink(gj), add = TRUE)
  writeLines(
    '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":{"type":"Polygon","coordinates":[[[72.5,18.5],[73.2,18.5],[73.2,19.2],[72.5,19.2],[72.5,18.5]]]}}]}',
    gj
  )
  df_gj <- nexgddp_geojson(
    "tas", "ssp245", "ACCESS-CM2", 2050, 2050,
    geojson_file = gj, months = 5, use_cache = FALSE
  )
  expect_gt(nrow(df_gj), 0L)
  expect_true(all(df_gj$latitude >= 18.5 & df_gj$latitude <= 19.2))
  expect_true(all(df_gj$longitude >= 72.5 & df_gj$longitude <= 73.2))
})

test_that("nexgddp_heat_stress computes heat stress indices from daily tas + hurs + sfcWind + rsds", {
  base <- data.frame(
    date = rep(c("2050-05-01", "2050-05-02"), times = 4),
    year = rep(2050L, 8),
    month = rep(5L, 8),
    day = rep(c(1L, 2L), times = 4),
    latitude = rep(19.125, 8),
    longitude = rep(72.875, 8),
    model = rep("ACCESS-CM2", 8),
    scenario = rep("ssp245", 8),
    variable = c("tas", "tas", "hurs", "hurs", "sfcWind", "sfcWind", "rsds", "rsds"),
    value = c(33.0, 35.0, 70.0, 65.0, 3.0, 2.5, 260.0, 280.0),
    stringsAsFactors = FALSE
  )

  hs_nosol <- nexgddp_heat_stress(data = base, solar_load = FALSE)
  hs_sol <- nexgddp_heat_stress(data = base, solar_load = TRUE)

  expect_equal(nrow(hs_nosol), 2L)
  expect_true(all(c(
    "temp_c", "rh", "dewpoint_c", "wet_bulb", "heat_index",
    "wbgt", "humidex", "wind_speed", "utci", "utci_stress",
    "wbgt_risk", "heat_index_risk"
  ) %in% names(hs_nosol)))
  expect_true("solar_radiation" %in% names(hs_sol))
  expect_true(all(hs_sol$utci > hs_nosol$utci))
  expect_true(all(hs_nosol$wet_bulb < hs_nosol$temp_c))

  bad_k <- data.frame(
    date = c("2050-05-01", "2050-05-01"),
    latitude = c(19.125, 19.125),
    longitude = c(72.875, 72.875),
    variable = c("tas", "hurs"),
    value = c(306.15, 70.0),
    stringsAsFactors = FALSE
  )
  expect_error(nexgddp_heat_stress(data = bad_k), "Kelvin")
  expect_error(nexgddp_heat_stress(data = bad_k[1, , drop = FALSE]), "tas.*hurs")
})

test_that(".nexgddp_aggregate_frequency sums pr only for accumulation = 'total'", {
  days <- seq(as.Date("2050-01-01"), as.Date("2050-01-31"), by = "day")
  df <- do.call(rbind, lapply(c("pr", "tas"), function(v) {
    data.frame(
      date = format(days), year = 2050L, month = 1L,
      day = as.integer(format(days, "%d")), latitude = 18.125, longitude = 72.125,
      model = "ACCESS-CM2", scenario = "ssp245", variable = v,
      value = if (v == "pr") 2 else 30, stringsAsFactors = FALSE
    )
  }))
  by_var <- function(out) stats::setNames(out$value, out$variable)
  expect_equal(by_var(.nexgddp_aggregate_frequency(df, "monthly")), c(pr = 62, tas = 30))
  expect_equal(
    by_var(.nexgddp_aggregate_frequency(df, "monthly", "daily_mean")),
    c(pr = 2, tas = 30)
  )
  # unconverted pr is a rate, so never summed
  expect_equal(by_var(.nexgddp_aggregate_frequency(df, "yearly", convert_units = FALSE))[["pr"]], 2)
})

test_that("NEX-GDDP NCCS helpers handle regional check, calendars, URL, and lon > 360", {
  expect_true(.nexgddp_is_regional_bbox(38.5, 6.5, 97.5, 68.0))
  expect_false(.nexgddp_is_regional_bbox(90, -60, 180, -180))

  expect_equal(.nexgddp_month_end_day(2020L, 2L, "GFDL-ESM4"), 29L)
  expect_equal(.nexgddp_month_end_day(2021L, 2L, "GFDL-ESM4"), 28L)
  expect_equal(.nexgddp_month_end_day(2020L, 12L, "UKESM1-0-LL"), 30L)
  expect_equal(.nexgddp_month_end_day(2020L, 2L, "UKESM1-0-LL"), 30L)

  expect_equal(
    .nexgddp_nccs_url_from_key("NEX-GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/tas/tas_2020.nc"),
    "https://ds.nccs.nasa.gov/thredds/ncss/grid/AMES/NEX/GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/tas/tas_2020.nc"
  )

  tmp_wrap <- tempfile(fileext = ".nc")
  on.exit(unlink(tmp_wrap), add = TRUE)
  make_synthetic_nexgddp_nc(
    tmp_wrap, "tas", 2020L, 5L,
    lats = c(51.125, 51.375),
    lons = c(359.625, 359.875, 360.125, 360.375, 361.125),
    calendar = "noleap"
  )
  df_w <- .nexgddp_read_local_nc(
    tmp_wrap, "tas", "GFDL-ESM4", "ssp245", 2020L, 1L,
    north = 52.0, south = 51.0, east = 1.0, west = -1.0, convert_units = TRUE
  )
  expect_true(all(c(-0.375, -0.125, 0.125, 0.375) %in% df_w$longitude))
  expect_false(any(df_w$longitude > 180))
})

test_that("NEX-GDDP NCCS sends explicit time bounds and retries HTTP 400 dayOfMonth", {
  on.exit(
    {
      if (exists("ncss_down", envir = .nexgddp_s3_env, inherits = FALSE)) {
        rm("ncss_down", envir = .nexgddp_s3_env)
      }
    },
    add = TRUE
  )

  tmp_src <- tempfile(fileext = ".nc")
  on.exit(unlink(tmp_src), add = TRUE)
  make_synthetic_nexgddp_nc(tmp_src, "tas", 2020L, 365L, calendar = "noleap")

  seen <- list()
  local_mocked_bindings(
    GET = function(url, query, ...) {
      seen[[length(seen) + 1L]] <<- query
      # Extract write_disk path from unnamed dots
      dots <- list(...)
      dest <- NULL
      for (el in dots) {
        if (inherits(el, "request") && !is.null(el$output$path)) {
          dest <- el$output$path
        }
      }
      if (length(seen) == 1L) {
        return(structure(list(status_code = 400L), class = "response"))
      }
      if (!is.null(dest)) file.copy(tmp_src, dest, overwrite = TRUE)
      structure(list(status_code = 200L), class = "response")
    },
    status_code = function(x) x$status_code,
    content = function(x, ...) "IllegalArgumentException: Value 29 for dayOfMonth",
    .package = "httr"
  )

  df <- .nexgddp_try_nccs_ncss(
    s3_key = "NEX-GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/tas/tas_2020.nc",
    variable = "tas", model = "GFDL-ESM4", scenario = "ssp245",
    year = 2020L, months = 1:2,
    north = 19.5, south = 18.0, east = 73.5, west = 72.0,
    convert_units = TRUE, timeout = 30
  )
  expect_equal(length(seen), 2L)
  expect_equal(seen[[1]]$time_start, "2020-01-01T00:00:00Z")
  expect_equal(seen[[1]]$time_end, "2020-02-29T23:59:59Z")
  expect_equal(seen[[2]]$time_end, "2020-02-28T23:59:59Z")
  expect_s3_class(df, "data.frame")
  expect_gt(nrow(df), 0L)
})

test_that("NEX-GDDP NCCS sets ncss_down on repeated timeout and returns NULL", {
  on.exit(
    {
      if (exists("ncss_down", envir = .nexgddp_s3_env, inherits = FALSE)) {
        rm("ncss_down", envir = .nexgddp_s3_env)
      }
    },
    add = TRUE
  )

  calls <- 0L
  local_mocked_bindings(
    GET = function(...) {
      calls <<- calls + 1L
      stop("Operation timed out after 60000 milliseconds")
    },
    .package = "httr"
  )
  out <- .nexgddp_try_nccs_ncss(
    s3_key = "NEX-GDDP-CMIP6/GFDL-ESM4/ssp245/r1i1p1f1/tas/tas_2020.nc",
    variable = "tas", model = "GFDL-ESM4", scenario = "ssp245",
    year = 2020L, months = 1:12,
    north = 38.5, south = 6.5, east = 97.5, west = 68.0
  )
  expect_null(out)
  expect_equal(calls, 2L)
  expect_true(isTRUE(get0("ncss_down", envir = .nexgddp_s3_env, ifnotfound = FALSE)))
})
