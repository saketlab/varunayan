t2m <- "2m_temperature"
box <- c(19.25, 72.75, 19, 73)

# each hour has the value 273.15 + month
fake_read <- function(log = new.env()) {
  log$n <- 0L
  function(path, nc_var, start, end, area) {
    log$n <- log$n + 1L
    lon <- seq(area[[2]], area[[4]], by = 0.25)
    lat <- seq(area[[1]], area[[3]], by = -0.25)
    n <- c(length(lon), length(lat), 24L * (as.integer(end - start) + 1L))
    list(values = array(273.15 + .month(start), n), lon = lon, lat = lat)
  }
}

s3_bbox <- function(start, end, frequency, source = "aws_s3", variables = t2m, ...) {
  suppressMessages(era5ify_bbox(
    "r", variables, start, end,
    north = 19.25, south = 19, east = 73, west = 72.75,
    frequency = frequency, source = source, ...
  ))
}

test_that("S3 URLs name the last day of the month", {
  base <- "https://nsf-ncar-era5.s3.amazonaws.com/e5.oper.an.sfc/"
  expect_equal(
    .aws_s3_era5_url(t2m, as.Date("2019-05-10")),
    paste0(base, "201905/e5.oper.an.sfc.128_167_2t.ll025sc.2019050100_2019053123.nc")
  )
  expect_equal(
    .aws_s3_era5_url("surface_pressure", as.Date("2024-02-01")),
    paste0(base, "202402/e5.oper.an.sfc.128_134_sp.ll025sc.2024020100_2024022923.nc")
  )
})

test_that("the S3 cache key matches Python's", {
  # pinned in python/tests/test_cache.py::test_aws_s3_key_matches_r
  expect_equal(
    .aws_s3_key(t2m, as.Date("2019-05-01"), as.Date("2019-05-31"), box),
    "era5_83e4f2ffa44e52cb9804bd05fb48eb29"
  )
})

test_that("requests that S3 cannot serve stop, or go to CDS with auto", {
  day <- as.Date("2019-05-01")
  local_mocked_bindings(get_cds_credentials = function(...) stop("none"))
  cases <- list(
    list(t2m, "pressure", 0.25, "dataset_type = 'single'"),
    list(t2m, "single", 0.5, "resolution = 0.25"),
    list("total_precipitation", "single", 0.25, "total_precipitation")
  )
  for (case in cases) {
    resolve <- function(source) {
      .resolve_era5_source(source, case[[1]], case[[2]], case[[3]], "daily", day, day)
    }
    expect_error(resolve("aws_s3"), case[[4]])
    expect_equal(resolve("auto")$source, "cds")
    expect_match(resolve("auto")$reason, case[[4]])
  }
})

test_that("auto picks the same source as Python", {
  # the same cases are in python/tests/test_aws_s3.py::test_auto_policy
  cases <- list(
    list("monthly", "2020-04-30", FALSE, FALSE, "aws_s3"),
    list("daily", "2020-04-30", TRUE, FALSE, "aws_s3"),
    list("monthly", "2019-07-31", TRUE, FALSE, "aws_s3"),
    list("monthly", "2019-08-31", TRUE, FALSE, "cds"),
    list("hourly", "2019-05-31", TRUE, TRUE, "aws_s3"),
    list("hourly", "2019-06-01", TRUE, TRUE, "cds"),
    list("hourly", "2019-06-01", FALSE, TRUE, "aws_s3")
  )
  for (case in cases) {
    local_mocked_bindings(get_cds_credentials = function(...) case[[3]])
    got <- .resolve_era5_source(
      "auto", t2m, "single", 0.25, case[[1]], as.Date("2019-05-01"), as.Date(case[[2]]),
      is_point = case[[4]]
    )
    expect_equal(got$source, case[[5]], info = paste(case[1:4], collapse = " "))
  }
})

test_that("auto takes CDS for a month that is not on S3", {
  today <- Sys.Date()
  local_mocked_bindings(get_cds_credentials = function(...) TRUE)
  for (on_s3 in c(TRUE, FALSE)) {
    local_mocked_bindings(.aws_s3_url_exists = function(url) on_s3)
    got <- .resolve_era5_source("auto", t2m, "single", 0.25, "daily", today, today)
    expect_equal(got$source, if (on_s3) "aws_s3" else "cds")
  }
})

test_that("S3 chunks are months, and whole months for monthly data", {
  spans <- function(frequency) {
    chunks <- .aws_s3_chunks(as.Date("2019-12-15"), as.Date("2020-02-10"), frequency, t2m)
    vapply(chunks, function(ch) paste(ch$start, ch$end), "")
  }
  expect_equal(spans("daily"), c("2019-12-15 2019-12-31", "2020-01-01 2020-01-31", "2020-02-01 2020-02-10"))
  expect_equal(spans("yearly"), c("2019-12-01 2019-12-31", "2020-01-01 2020-01-31", "2020-02-01 2020-02-29"))
})

test_that(".aws_s3_read cuts days and boxes, also across 0 and 180 degrees", {
  path <- withr::local_tempfile(fileext = ".nc")
  lats <- seq(10, 8, by = -0.25)
  lons <- seq(0, 359.75, by = 0.25)
  era5_make_nc(path,
    vars = list(VAR_2T = function(lon, lat, tidx) lon + 1000 * lat + 1e5 * tidx),
    lats = lats, lons = lons, time_name = "time", metadata = FALSE,
    times = seq(as.POSIXct("2019-05-01", tz = "UTC"), by = "hour", length.out = 72)
  )
  boxes <- list(c(-0.5, 0), c(-0.25, 0.25), c(-180, -179.75), c(179.75, 180), c(72.75, 73))
  for (b in boxes) {
    got <- .aws_s3_read(path, "VAR_2T", as.Date("2019-05-02"), as.Date("2019-05-03"), c(9.75, b[1], 9, b[2]))
    lon <- seq(b[1], b[2], by = 0.25)
    lat <- c(9.75, 9.5, 9.25, 9)
    expect_equal(got$lon, lon)
    expect_equal(got$lat, lat)
    want <- expand.grid(lon = lon %% 360, lat = lat, tidx = 25:72)
    expect_equal(as.vector(got$values), want$lon + 1000 * want$lat + 1e5 * want$tidx)
  }
  globe <- .aws_s3_read(path, "VAR_2T", as.Date("2019-05-01"), as.Date("2019-05-01"), c(9.75, -180, 9, 180))
  expect_equal(globe$lon, seq(-180, 179.75, by = 0.25))
  expect_error(
    .aws_s3_read(path, "VAR_2T", as.Date("2019-05-04"), as.Date("2019-05-04"), c(9.75, 1, 9, 2)), "only 72 hours"
  )
})

test_that("a damaged S3 file stops the request and is not cached", {
  d <- era5_local_cache()
  path <- withr::local_tempfile(fileext = ".nc")
  set.seed(1)
  x <- list(values = array(rnorm(80 * 40 * 48, 280), c(80, 40, 48)), lon = 60 + 0:79 / 4, lat = 30 - 0:39 / 4)
  .aws_s3_write(x, "VAR_2T", as.Date("2019-05-01"), path)
  bytes <- readBin(path, "raw", file.size(path))
  middle <- seq(floor(length(bytes) * 0.4), floor(length(bytes) * 0.6))
  bytes[middle] <- as.raw(0)
  writeBin(bytes, path)
  local_mocked_bindings(.aws_s3_era5_url = function(...) path)
  day <- as.Date(c("2019-05-01", "2019-05-02"))
  expect_error(download_era5_aws_s3(t2m, day[1], day[2], c(30, 60, 20.25, 79.75)), "Cannot read")
  expect_length(list.files(d, recursive = TRUE), 0)
})

test_that("S3 files keep missing values, and means match the hourly data", {
  file <- withr::local_tempfile(fileext = ".nc")
  set.seed(1)
  values <- array(rnorm(2 * 2 * 48, 280), c(2, 2, 48))
  values[1, 1, ] <- NA
  .aws_s3_write(list(values = values, lon = c(72.75, 73), lat = c(19.25, 19)), "t2m", as.Date("2019-05-30"), file)
  hourly <- suppressMessages(process_netcdf_to_dataframe(file))
  expect_equal(nrow(hourly), 3 * 48)
  expect_equal(range(hourly$datetime), as.POSIXct(c("2019-05-30 00:00", "2019-05-31 23:00"), tz = "UTC"))
  for (frequency in c("daily", "weekly", "monthly")) {
    expect_equal(
      era5_grid_output(.aws_s3_means(file, frequency), frequency),
      era5_grid_output(hourly, frequency),
      tolerance = 1e-7
    )
  }
})

test_that("bbox and point requests bypass CDS", {
  era5_local_cache()
  local_mocked_bindings(
    .aws_s3_read = fake_read(),
    .cds_download = function(...) stop("CDS must not run"),
    download_era5_timeseries = function(...) stop("CDS must not run")
  )
  daily <- s3_bbox("2019-05-15", "2019-05-16", "daily")
  expect_equal(nrow(daily), 2L * 4L)
  expect_equal(daily$value, rep(5, 8), tolerance = 1e-4)
  point <- suppressMessages(era5ify_point(
    "r", t2m, "2019-05-15", "2019-05-15",
    lat = 19.05, lon = 72.8, source = "aws_s3"
  ))
  expect_equal(nrow(point), 24L)
  expect_equal(unique(point[c("latitude", "longitude")]), data.frame(latitude = 19, longitude = 72.75))
})

test_that("a yearly mean weighs months by their days", {
  era5_local_cache()
  local_mocked_bindings(.aws_s3_read = fake_read())
  # the same value is in python/tests/test_aws_s3.py
  out <- s3_bbox("2019-01-10", "2019-02-10", "yearly")
  expect_equal(out$value, rep((31 * 1 + 28 * 2) / 59, 4), tolerance = 1e-4)
})

test_that("the S3 cache has one file per variable and month", {
  era5_local_cache()
  log <- new.env()
  local_mocked_bindings(.aws_s3_read = fake_read(log))
  first <- s3_bbox("2019-05-01", "2019-06-30", "daily")
  expect_equal(log$n, 2L)
  expect_equal(s3_bbox("2019-05-01", "2019-06-30", "daily"), first)
  expect_equal(log$n, 2L)
  s3_bbox("2019-05-01", "2019-07-01", "daily")
  expect_equal(log$n, 3L)
  s3_bbox("2019-05-01", "2019-06-30", "daily", variables = c(t2m, "surface_pressure"))
  expect_equal(log$n, 5L)
})

test_that("auto reads S3 when the CDS queue is full", {
  era5_local_cache()
  calls <- 0L
  local_mocked_bindings(
    get_cds_credentials = function(...) TRUE,
    compute_optimal_chunk_size = function(...) 5L,
    .aws_s3_read = fake_read(),
    download_era5_single = function(...) {
      calls <<- calls + 1L
      .stop_cds_request_failed("Maximum number queued requests")
    }
  )
  expect_warning(out <- s3_bbox("2010-01-01", "2019-12-31", "monthly", "auto"), "queue is full")
  expect_equal(calls, 1L)
  expect_equal(nrow(out), 120L * 4L)
  expect_error(s3_bbox("2010-01-01", "2019-12-31", "monthly", "cds"), class = "cds_request_failed")
})

test_that("an auto point request reads S3 after a time-series failure", {
  era5_local_cache()
  local_mocked_bindings(
    get_cds_credentials = function(...) TRUE,
    .era5_point_series = function(...) stop("down"),
    .aws_s3_read = fake_read()
  )
  out <- suppressMessages(era5ify_point("r", t2m, "2019-05-01", "2019-06-15", lat = 19.05, lon = 72.8))
  expect_equal(nrow(out), 46L * 24L)
})
