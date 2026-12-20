make_cmip6_zip <- function(path, var_name = "tas", units = "K",
                           lons = c(70, 75, 290), lats = c(15, 20),
                           time_vals = c(15, 45),
                           time_units = "days since 2050-01-01",
                           calendar = "360_day",
                           vals = NULL,
                           plev = NULL,
                           include_time = TRUE) {
  tmp_dir <- tempfile("cmip6_synth_")
  dir.create(tmp_dir, recursive = TRUE)
  on.exit(unlink(tmp_dir, recursive = TRUE), add = TRUE)

  nc_path <- file.path(tmp_dir, paste0(var_name, "_test.nc"))
  lon_dim <- ncdf4::ncdim_def("lon", "degrees_east", lons)
  lat_dim <- ncdf4::ncdim_def("lat", "degrees_north", lats)
  dims <- list(lon_dim, lat_dim)
  shape <- c(length(lons), length(lats))

  if (!is.null(plev)) {
    plev_dim <- ncdf4::ncdim_def("plev", "Pa", plev)
    dims <- c(dims, list(plev_dim))
    shape <- c(shape, length(plev))
  }
  if (include_time) {
    time_dim <- ncdf4::ncdim_def("time", time_units, time_vals, unlim = FALSE)
    dims <- c(dims, list(time_dim))
    shape <- c(shape, length(time_vals))
  }

  vdef <- ncdf4::ncvar_def(var_name, units, dims, missval = 1e20, prec = "double")
  nc <- ncdf4::nc_create(nc_path, vdef)
  if (is.null(vals)) {
    vals <- array(seq_len(prod(shape)) + 290, dim = shape)
  }
  ncdf4::ncvar_put(nc, vdef, vals)
  if (include_time) {
    ncdf4::ncatt_put(nc, "time", "calendar", calendar)
  }
  ncdf4::nc_close(nc)

  old_wd <- getwd()
  on.exit(setwd(old_wd), add = TRUE)
  setwd(tmp_dir)
  utils::zip(zipfile = path, files = basename(nc_path), flags = "-q")
  path
}

test_that("CMIP6 metadata catalogs have expected dimensions and columns", {
  vars <- list_cmip6_variables()
  expect_s3_class(vars, "data.frame")
  expect_equal(nrow(vars), 51L)
  expect_equal(
    names(vars),
    c(
      "variable", "cmip6_name", "description", "raw_unit", "unit",
      "requires_level", "temporal_resolution", "era5_equivalent"
    )
  )
  expect_equal(sum(vars$requires_level), 6L)
  expect_true("near_surface_air_temperature" %in% vars$variable)
  expect_equal(vars$cmip6_name[vars$variable == "near_surface_air_temperature"], "tas")
  expect_equal(vars$unit[vars$variable == "precipitation"], "mm/day")

  models <- list_cmip6_models()
  expect_s3_class(models, "data.frame")
  expect_equal(nrow(models), 58L)
  expect_equal(names(models), c("model", "label", "country"))
  expect_true(all(c("cnrm_cm6_1", "ipsl_cm6a_lr", "iitm_esm", "ukesm1_0_ll") %in% models$model))

  exps <- list_cmip6_experiments()
  expect_s3_class(exps, "data.frame")
  expect_equal(nrow(exps), 9L)
  expect_equal(names(exps), c("experiment", "label", "start_year", "end_year", "description"))
  expect_true(all(c("historical", "ssp2_4_5", "ssp5_8_5") %in% exps$experiment))
})

test_that("CMIP6 input validation catches invalid arguments cleanly", {
  v_fn <- varunayan:::.validate_cmip6_inputs

  expect_error(v_fn("bad_var", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "monthly", 1:12, NULL), "Invalid CMIP6 variable")
  expect_error(v_fn("near_surface_air_temperature", "rcp85", "cnrm_cm6_1", 2040, 2045, "monthly", 1:12, NULL), "Invalid CMIP6 experiment")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "fake_gcm", 2040, 2045, "monthly", 1:12, NULL), "Invalid CMIP6 model")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "hourly", 1:12, NULL), "Invalid temporal_resolution")
  expect_error(v_fn("surface_altitude", "historical", "cnrm_cm6_1", 2000, 2005, "monthly", 1:12, NULL), "does not support temporal_resolution")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "cnrm_cm6_1", NULL, 2045, "monthly", 1:12, NULL), "start_year and end_year")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "cnrm_cm6_1", 2050, 2040, "monthly", 1:12, NULL), "start_year must be")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "cnrm_cm6_1", 1800, 2040, "monthly", 1:12, NULL), "1850-2300")
  expect_error(v_fn("near_surface_air_temperature", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "monthly", 13, NULL), "between 1 and 12")
  expect_error(v_fn("air_temperature", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "monthly", 1:12, NULL), "require the `levels`")
  expect_error(v_fn("air_temperature", "ssp2_4_5", "cnrm_cm6_1", 2040, 2045, "monthly", 1:12, "999"), "Invalid CMIP6 pressure level")
})

test_that("CMIP6 request payload matches CDS projections-cmip6 schema", {
  req <- varunayan:::.build_cmip6_request(
    variable = "near_surface_air_temperature",
    experiment = "ssp2_4_5",
    model = "cnrm_cm6_1",
    temporal_resolution = "monthly",
    years = 2040:2041,
    months = c(1, 6),
    levels = c("850"),
    area = c(35, 68, 8, 97)
  )
  expect_equal(req$dataset_short_name, "projections-cmip6")
  expect_equal(req$temporal_resolution, "monthly")
  expect_equal(req$variable, "near_surface_air_temperature")
  expect_equal(req$experiment, "ssp2_4_5")
  expect_equal(req$model, "cnrm_cm6_1")
  expect_equal(req$year, list("2040", "2041"))
  expect_equal(req$month, list("01", "06"))
  expect_null(req$level) # omitted for single-level variables
  expect_equal(req$area, c(35, 68, 8, 97))

  req_pl <- varunayan:::.build_cmip6_request(
    variable = "air_temperature",
    experiment = "ssp5_8_5",
    model = "ipsl_cm6a_lr",
    temporal_resolution = "daily",
    years = 2050L,
    months = 5L,
    levels = c("850", "500")
  )
  expect_equal(req_pl$level, list("850", "500"))

  req_fx <- varunayan:::.build_cmip6_request(
    variable = "surface_altitude",
    experiment = "historical",
    model = "cnrm_cm6_1",
    temporal_resolution = "fixed"
  )
  expect_null(req_fx$year)
  expect_null(req_fx$month)
})

test_that("CF calendar parser decodes standard, noleap, all_leap, and 360_day calendars", {
  parse_t <- varunayan:::.parse_cf_time

  # 360_day including Feb 30 (day offset 59 from Jan 1)
  t360 <- parse_t(c(0, 59, 360), "days since 2050-01-01 00:00:00", "360_day")
  expect_equal(t360$date, c("2050-01-01", "2050-02-30", "2051-01-01"))

  # noleap / 365_day: 2024 is leap in Gregorian, not in noleap (day 59 = Mar 1)
  tnl <- parse_t(c(58, 59, 365), "days since 2024-01-01", "noleap")
  expect_equal(tnl$date, c("2024-02-28", "2024-03-01", "2025-01-01"))

  # standard Gregorian: 2024 has Feb 29 (day 59 = Feb 29)
  tstd <- parse_t(c(58, 59, 60), "days since 2024-01-01", "proleptic_gregorian")
  expect_equal(tstd$date, c("2024-02-28", "2024-02-29", "2024-03-01"))

  tmo <- parse_t(c(0, 1, 12), "months since 2050-01-01", "standard")
  expect_equal(tmo$year, c(2050L, 2050L, 2051L))
  expect_equal(tmo$month, c(1L, 2L, 1L))

  # expected dates from cftime; Python has the same cases
  days <- c(577736, 577737, 700000)
  dates <- function(cal) parse_t(days, "days since 0001-01-01", cal)$date
  expect_equal(dates("standard"), c("1582-10-04", "1582-10-15", "1917-07-14"))
  expect_equal(dates("julian"), c("1582-10-04", "1582-10-05", "1917-07-01"))
  expect_equal(dates("proleptic_gregorian"), c("1582-10-16", "1582-10-17", "1917-07-16"))
  expect_equal(parse_t(47.5, "hours since 1850-01-01 00:30", "")$date, "1850-01-03")
  expect_error(parse_t(1, "days since 1850-01-01", "lunar"), "Unsupported calendar")
})

test_that("cmip6_bbox parses ZIP NetCDF, wraps 0..360 lon, converts units, and caches", {
  tmp_cache <- tempfile("cmip6_cache_")
  tmp_out <- tempfile("cmip6_out_")
  dir.create(tmp_cache, recursive = TRUE)
  dir.create(tmp_out, recursive = TRUE)
  on.exit(unlink(c(tmp_cache, tmp_out), recursive = TRUE), add = TRUE)

  old_opt <- options(varunayan.cache_dir = tmp_cache)
  on.exit(options(old_opt), add = TRUE)

  calls <- 0L
  testthat::local_mocked_bindings(
    .require_cds_credentials = function() invisible(TRUE),
    .package = "varunayan"
  )
  testthat::local_mocked_bindings(
    wf_request = function(request, transfer = TRUE, path = tempdir(), ...) {
      calls <<- calls + 1L
      zip_path <- file.path(path, request$target)
      if (request$variable == "precipitation") {
        # 1e-4 kg m-2 s-1 = 8.64 mm/day
        make_cmip6_zip(
          zip_path,
          var_name = "pr", units = "kg m-2 s-1",
          lons = c(70, 75, 290), lats = c(15, 20),
          time_vals = c(15, 45), time_units = "days since 2050-01-01",
          calendar = "360_day", vals = array(1e-4, dim = c(3, 2, 2))
        )
      } else {
        # 300.15 K = 27.0 C
        make_cmip6_zip(
          zip_path,
          var_name = "tas", units = "K",
          lons = c(70, 75, 290), lats = c(15, 20),
          time_vals = c(15, 45), time_units = "days since 2050-01-01",
          calendar = "360_day", vals = array(300.15, dim = c(3, 2, 2))
        )
      }
      zip_path
    },
    .package = "varunayan"
  )

  df <- suppressMessages(cmip6_bbox(
    variables = c("near_surface_air_temperature", "precipitation"),
    experiment = "ssp2_4_5",
    model = "cnrm_cm6_1",
    start_year = 2050, end_year = 2050,
    north = 25, south = 10, east = 80, west = 65,
    months = c(1, 2),
    output_dir = tmp_out,
    use_cache = TRUE
  ))

  expect_equal(calls, 2L)
  # Longitude 290 wraps to -70 and is excluded by [65, 80] bbox; 2 lons x 2 lats x 2 months x 2 vars = 16
  expect_equal(nrow(df), 16L)
  expect_true(all(df$longitude %in% c(70, 75)))
  expect_equal(
    df$value[df$variable == "near_surface_air_temperature"],
    rep(27.0, 8L),
    tolerance = 1e-6
  )
  # 8.64 mm/day: monthly totals by default (31 days in Jan, 28 in Feb 2050).
  pr <- df[df$variable == "precipitation", ]
  expect_equal(pr$value, 8.64 * ifelse(pr$month == 1, 31, 28), tolerance = 1e-6)

  df2 <- suppressMessages(cmip6_bbox(
    variables = c("near_surface_air_temperature", "precipitation"),
    experiment = "ssp2_4_5",
    model = "cnrm_cm6_1",
    start_year = 2050, end_year = 2050,
    north = 25, south = 10, east = 80, west = 65,
    months = c(1, 2),
    output_dir = tmp_out,
    use_cache = TRUE,
    accumulation = "daily_mean"
  ))
  expect_equal(calls, 2L)
  expect_equal(df2[names(df2) != "value"], df[names(df) != "value"])
  expect_equal(df2$value[df2$variable == "precipitation"], rep(8.64, 8L), tolerance = 1e-6)
  expect_equal(cache_stats()$n_cmip6, 2L)
})

test_that("cmip6 requests go to CDS as one batch, with and without the cache", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir(), varunayan.cds_workers = 3L)
  tmp_out <- withr::local_tempdir()
  batches <- list()
  local_mocked_bindings(
    .require_cds_credentials = function() invisible(TRUE),
    wf_request = function(...) stop("not in the batch")
  )
  local_mocked_bindings(
    wf_request_batch = function(request_list, workers, path, ...) {
      batches[[length(batches) + 1L]] <<- vapply(request_list, function(r) r$experiment, "")
      for (r in request_list) {
        make_cmip6_zip(
          file.path(path, r$target),
          var_name = "tas", units = "K", lons = c(70, 75), lats = c(15, 20),
          time_vals = 15, time_units = "days since 2050-01-01", calendar = "standard",
          vals = array(if (r$experiment == "ssp2_4_5") 290.15 else 300.15, dim = c(2, 2, 1))
        )
      }
    },
    .package = "ecmwfr"
  )
  run <- function(use_cache) {
    suppressMessages(cmip6_bbox(
      "near_surface_air_temperature", c("ssp2_4_5", "ssp5_8_5"), "cnrm_cm6_1", 2050, 2050,
      north = 25, south = 10, east = 80, west = 65, months = 1,
      output_dir = tmp_out, use_cache = use_cache
    ))
  }
  uncached <- run(FALSE)
  expect_equal(unique(uncached$experiment), c("ssp2_4_5", "ssp5_8_5"))
  expect_equal(uncached$value, rep(c(17, 27), each = 4), tolerance = 1e-5)
  expect_length(list.files(tmp_out), 0)
  expect_equal(run(TRUE), uncached)
  expect_equal(run(TRUE), uncached)
  expect_equal(batches, rep(list(c("ssp2_4_5", "ssp5_8_5")), 2))
})

test_that("cmip6_point selects nearest grid cell and handles pressure levels and fixed vars", {
  tmp_out <- tempfile("cmip6_pt_")
  dir.create(tmp_out, recursive = TRUE)
  on.exit(unlink(tmp_out, recursive = TRUE), add = TRUE)

  testthat::local_mocked_bindings(
    .require_cds_credentials = function() invisible(TRUE),
    .package = "varunayan"
  )
  testthat::local_mocked_bindings(
    wf_request = function(request, transfer = TRUE, path = tempdir(), ...) {
      zip_path <- file.path(path, request$target)
      if (request$temporal_resolution == "fixed") {
        make_cmip6_zip(
          zip_path,
          var_name = "orog", units = "m",
          lons = c(72, 74), lats = c(18, 20),
          vals = array(c(100, 200, 300, 400), dim = c(2, 2)),
          include_time = FALSE
        )
      } else {
        make_cmip6_zip(
          zip_path,
          var_name = "ta", units = "K",
          lons = c(72, 74), lats = c(18, 20),
          plev = c(85000, 50000),
          time_vals = c(0, 1), time_units = "days since 2050-05-01",
          calendar = "noleap",
          vals = array(283.15, dim = c(2, 2, 2, 2))
        )
      }
      zip_path
    },
    .package = "varunayan"
  )

  # Nearest cell to (19.8, 72.1) is (20, 72)
  df_pl <- suppressMessages(cmip6_point(
    variables = "air_temperature",
    experiment = "ssp5_8_5",
    model = "ipsl_cm6a_lr",
    start_year = 2050, end_year = 2050,
    latitude = 19.8, longitude = 72.1,
    temporal_resolution = "daily",
    months = 5,
    levels = c("850", "500"),
    output_dir = tmp_out,
    use_cache = FALSE
  ))
  expect_true(all(df_pl$latitude == 20 & df_pl$longitude == 72))
  expect_equal(sort(unique(df_pl$level)), c("500", "850"))
  expect_equal(unique(df_pl$date), c("2050-05-01", "2050-05-02"))
  expect_equal(unique(df_pl$value), 10.0, tolerance = 1e-6)

  df_fx <- suppressMessages(cmip6_point(
    variables = "surface_altitude",
    experiment = "historical",
    model = "cnrm_cm6_1",
    latitude = 18.1, longitude = 72.1,
    temporal_resolution = "fixed",
    output_dir = tmp_out,
    use_cache = FALSE
  ))
  expect_equal(nrow(df_fx), 1L)
  expect_equal(df_fx$value, 100)
  expect_false("year" %in% names(df_fx))
})

test_that("cmip6_geojson filters points to GeoJSON polygon", {
  tmp_out <- tempfile("cmip6_geo_")
  dir.create(tmp_out, recursive = TRUE)
  on.exit(unlink(tmp_out, recursive = TRUE), add = TRUE)

  geo_path <- file.path(tmp_out, "poly.geojson")
  poly <- sf::st_sf(
    geometry = sf::st_sfc(
      sf::st_polygon(list(rbind(c(69, 14), c(73, 14), c(73, 18), c(69, 18), c(69, 14)))),
      crs = 4326
    )
  )
  sf::st_write(poly, geo_path, quiet = TRUE)

  testthat::local_mocked_bindings(
    .require_cds_credentials = function() invisible(TRUE),
    .package = "varunayan"
  )
  testthat::local_mocked_bindings(
    wf_request = function(request, transfer = TRUE, path = tempdir(), ...) {
      zip_path <- file.path(path, request$target)
      make_cmip6_zip(
        zip_path,
        var_name = "tas", units = "K",
        lons = c(70, 75), lats = c(15, 20),
        time_vals = c(15), time_units = "days since 2050-01-01",
        calendar = "standard", vals = array(298.15, dim = c(2, 2, 1))
      )
      zip_path
    },
    .package = "varunayan"
  )

  df_geo <- suppressMessages(cmip6_geojson(
    variables = "near_surface_air_temperature",
    experiment = "ssp2_4_5",
    model = "cnrm_cm6_1",
    start_year = 2050, end_year = 2050,
    geojson_file = geo_path,
    months = 1,
    output_dir = tmp_out,
    use_cache = FALSE
  ))
  # Only (15, 70) lies inside [69..73] x [14..18]
  expect_equal(nrow(df_geo), 1L)
  expect_equal(df_geo$latitude, 15)
  expect_equal(df_geo$longitude, 70)
  expect_equal(df_geo$value, 25.0, tolerance = 1e-6)
})
