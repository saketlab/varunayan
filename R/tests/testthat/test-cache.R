# Tests for R/cache.R. Every test redirects get_cache_dir() to a temp dir.

era5_touch <- function(dir, name, bytes = 1024L, mtime = NULL) {
  p <- file.path(dir, name)
  writeBin(as.raw(rep(1L, bytes)), p)
  if (!is.null(mtime)) Sys.setFileTime(p, mtime)
  p
}

test_that("get_cache_dir honours create and defaults to R_user_dir", {
  withr::local_options(varunayan.cache_dir = NULL)
  withr::local_envvar(VARUNAYAN_CACHE_DIR = NA)
  fake <- tempfile("userdir")
  local_mocked_bindings(R_user_dir = function(package, which) {
    expect_equal(package, "varunayan")
    expect_equal(which, "cache")
    fake
  })
  expect_equal(get_cache_dir(create = FALSE), fake)
  expect_false(dir.exists(fake))
  expect_equal(get_cache_dir(create = TRUE), fake)
  expect_true(dir.exists(fake))
  unlink(fake, recursive = TRUE)
})

test_that("get_cache_dir respects the varunayan.cache_dir option", {
  d <- tempfile("optcache")
  withr::local_options(varunayan.cache_dir = d)
  local_mocked_bindings(R_user_dir = function(...) stop("should not be called"))
  expect_equal(get_cache_dir(create = FALSE), d)
  expect_false(dir.exists(d))
  get_cache_dir()
  expect_true(dir.exists(d))
  unlink(d, recursive = TRUE)
})

test_that("VARUNAYAN_CACHE_DIR sets the directory when the option is unset", {
  withr::local_options(varunayan.cache_dir = NULL)
  d <- tempfile("envcache")
  withr::local_envvar(VARUNAYAN_CACHE_DIR = d)
  expect_equal(get_cache_dir(create = FALSE), d)
})

test_that(".source_cache_key matches Python's cache.source_cache_key", {
  # the same fields give this key in python/tests/test_cache.py
  key <- .source_cache_key(list(
    source = "nexgddp", model = "ACCESS-CM2", year = 2046L, months = 1:12,
    bbox = c(19.076, 19.076, 72.878, -0.1), convert_units = TRUE,
    version = "latest", coords = list(c(1.5, 2), c(3, -0))
  ))
  expect_equal(key, "nexgddp_c870d71297f7525abfbe5a1c47ca7346")
})

test_that("cached tables keep their column types", {
  era5_local_cache()
  df <- data.frame(
    date = c("2046-01-01", NA), year = c(2046L, NA), value = c(1 / 3, NA),
    day = as.Date(c("2020-01-02", NA)),
    time = as.POSIXct(c("2020-01-02 03:04:05", NA), tz = "UTC"),
    flag = c(TRUE, NA), stringsAsFactors = FALSE
  )
  .save_cached_frame("modis_k", df)
  expect_identical(.load_cached_frame("modis_k"), df)
  expect_null(.load_cached_frame("modis_missing"))
  empty <- data.frame(a = numeric(0), s = character(0))
  .save_cached_frame("modis_e", empty)
  expect_identical(.load_cached_frame("modis_e"), empty)
})

test_that("check_cache returns NULL when cache dir is missing or empty", {
  d <- era5_local_cache()
  expect_null(check_cache("era5_x"))
  dir.create(d)
  expect_null(check_cache("era5_x"))
})

test_that(".cache_download / check_cache round trip", {
  d <- era5_local_cache()
  src <- withr::local_tempfile(fileext = ".nc")
  writeLines("payload", src)
  key <- .source_cache_key(list(source = "era5", variable = "t2m"))

  cached <- .cache_download(src, key)
  expect_equal(cached, file.path(d, "era5", paste0(key, ".nc")))
  expect_false(file.exists(src))
  expect_equal(readLines(cached), "payload")
  expect_equal(check_cache(key), cached)
  expect_null(check_cache(.source_cache_key(list(source = "era5", variable = "tp"))))

  # CDS can send a ZIP, and Python names every CMIP6 archive .zip
  for (case in list(c("era5", "PK"), c("cmip6", "PK"), c("cmip6", "CDF"))) {
    key <- .source_cache_key(list(source = case[1], variable = case[2]))
    writeLines(case[2], src)
    cached <- .cache_download(src, key)
    expect_equal(cached, file.path(d, case[1], paste0(key, ".zip")))
    expect_equal(check_cache(key), cached)
  }

  # files from the old flat layout are still found
  legacy <- era5_touch(d, "era5_legacy.nc")
  expect_equal(check_cache("era5_legacy"), legacy)
})


cache_fx_touch <- function(d, source, name, ...) {
  dir.create(file.path(d, source), recursive = TRUE, showWarnings = FALSE)
  era5_touch(file.path(d, source), name, ...)
}

test_that("list_cache reads the per-source directories", {
  d <- era5_local_cache()
  expect_message(res <- list_cache(), "The cache has no files")
  expect_equal(nrow(res), 0)
  expect_named(res, c("file", "source", "size_mb", "modified"))

  cache_fx_touch(d, "era5", "era5_a.nc", bytes = 1024^2)
  cache_fx_touch(d, "imd", "rainfall_0.25_2020.nc", bytes = 1024^2 / 2)
  cache_fx_touch(d, "nexgddp", "nexgddp_x.json.gz")
  cache_fx_touch(d, "modis", "modis_y.json.gz.part")
  era5_touch(d, "cru_ts_old.rds")
  era5_touch(d, "ignored.txt")

  expect_message(res <- list_cache(), "The cache has 4 file\\(s\\)")
  expect_setequal(res$source, c("era5", "imd", "nexgddp", "cru_ts"))
  expect_equal(res$size_mb[res$file == "era5_a.nc"], 1)
  expect_equal(res$size_mb[res$file == "rainfall_0.25_2020.nc"], 0.5)
  expect_equal(suppressMessages(list_cache(source = "IMD"))$file, "rainfall_0.25_2020.nc")
  expect_equal(suppressMessages(list_cache(source = "cru_ts"))$file, "cru_ts_old.rds")
})

test_that("cache_stats reports counts and sizes", {
  d <- era5_local_cache()
  s <- cache_stats()
  expect_false(s$exists)
  expect_equal(s$n_files, 0)
  expect_equal(s$location, d)

  dir.create(d)
  s <- cache_stats()
  expect_true(s$exists)
  expect_equal(s$n_files, 0)

  cache_fx_touch(d, "era5", "era5_1.nc", bytes = 1024^2, mtime = as.POSIXct("2020-01-01 00:00:00"))
  cache_fx_touch(d, "era5", "era5_2.nc", bytes = 1024^2)
  cache_fx_touch(d, "imd", "tmax_1.0_2020.grd", bytes = 1024^2)
  s <- cache_stats()
  expect_equal(s$n_files, 3)
  expect_equal(s$n_era5, 2)
  expect_equal(s$n_imd, 1)
  expect_equal(s$total_size_mb, 3)
  expect_equal(s$oldest_file, "2020-01-01 00:00:00")
})

test_that("show_cache_info prints a per-source summary", {
  d <- era5_local_cache()
  suppressMessages(expect_message(res <- show_cache_info(), "Cache is empty"))
  expect_null(res)

  cache_fx_touch(d, "era5", "era5_1.nc", bytes = 1024^2)
  cache_fx_touch(d, "imd", "tmax_1.0_2020.grd", bytes = 1024^2)
  msgs <- testthat::capture_messages(res <- show_cache_info())
  expect_true(any(grepl("The cache has 2 file", msgs)))
  expect_true(any(grepl("imd: 1 files", msgs)))
  expect_true(any(grepl("era5: 1 files", msgs)))
  expect_named(res, c("name", "source", "size_mb", "mtime"))
  expect_setequal(res$name, c("era5_1.nc", "tmax_1.0_2020.grd"))
})

test_that("clear_cache without confirmation filters by source and age", {
  d <- era5_local_cache()
  expect_message(expect_equal(clear_cache(confirm = FALSE), 0), "No files match")

  old <- Sys.time() - 10 * 86400
  cache_fx_touch(d, "era5", "era5_old.nc", mtime = old)
  cache_fx_touch(d, "era5", "era5_new.nc")
  cache_fx_touch(d, "imd", "tmax_1.0_2019.grd", mtime = old)
  cache_fx_touch(d, "imd", "tmax_1.0_2020.grd")

  expect_message(n <- clear_cache(source = "era5", older_than = 30, confirm = FALSE), "No files match")
  expect_equal(n, 0)

  expect_message(n <- clear_cache(source = "era5", older_than = 5, confirm = FALSE), "Deleted 1 file")
  expect_equal(n, 1)
  expect_equal(list.files(file.path(d, "era5")), "era5_new.nc")

  expect_message(n <- clear_cache(source = "imd", confirm = FALSE), "Deleted 2 file")
  expect_equal(n, 2)

  expect_message(n <- clear_cache(confirm = FALSE), "Deleted 1 file")
  expect_equal(n, 1)
  expect_length(list.files(d, recursive = TRUE), 0)
})

test_that("clear_cache with confirmation cancels on a non-'yes' answer", {
  # readline() returns "" immediately in non-interactive sessions
  skip_if(interactive())
  d <- era5_local_cache()
  cache_fx_touch(d, "era5", "era5_a.nc")

  testthat::capture_output(
    msgs <- testthat::capture_messages(n <- clear_cache(confirm = TRUE))
  )
  expect_equal(n, 0)
  expect_true(any(grepl("The function will delete 1 file", msgs)))
  expect_true(any(grepl("Canceled", msgs)))
  expect_true(file.exists(file.path(d, "era5", "era5_a.nc")))
})

test_that("populate_sample_cache warns when no sample directory exists", {
  era5_local_cache()
  withr::local_dir(withr::local_tempdir())
  expect_warning(res <- populate_sample_cache(), "Cannot find the sample data directory")
  expect_null(res)
})

test_that("populate_sample_cache caches available samples once", {
  d <- era5_local_cache()
  wd <- withr::local_tempdir()
  dir.create(file.path(wd, "imd_samples"))
  writeLines("rain", file.path(wd, "imd_samples", "rain_2024.nc"))
  writeLines("tmax", file.path(wd, "imd_samples", "tmax_2024.grd"))
  withr::local_dir(wd)

  res <- suppressMessages(populate_sample_cache())
  expect_length(res, 2)
  expect_true(all(file.exists(unlist(res))))
  expect_true(all(startsWith(unlist(res), d)))

  msgs <- testthat::capture_messages(res2 <- populate_sample_cache())
  expect_true(any(grepl("already in the cache", msgs)))
  expect_equal(unname(unlist(res2)), unname(unlist(res)))

  res3 <- suppressMessages(populate_sample_cache(force = TRUE))
  expect_length(res3, 2)
})

test_that("ERA5 request keys match Python's", {
  hourly <- .era5_request(
    c("total_precipitation", "2m_temperature"), "2020-01-30", "2020-02-01", FALSE,
    area = c(20, 72, 19.75, 72.25), resolution = 0.25
  )
  monthly <- .era5_request(
    "temperature", "2020-11-05", "2020-12-01", TRUE,
    area = c(20, 72, 19.75, 72.25), pressure_levels = c("850", "1000")
  )
  # pinned in python/tests/test_cache.py::test_era5_request_key_matches_r
  expect_equal(.era5_request_key(hourly), "era5_833e9e46b6c8eb120f7ef21348cf5491")
  expect_equal(.era5_request_key(monthly), "era5_cd27bef41700abd7e84211abcd351c65")
  daily <- .era5_request(
    "temperature", "2021-01-30", "2021-02-02", FALSE, c(20, 72, 19.75, 72.25), 0.25,
    c("850", "1000"), "daily_mean"
  )
  expect_equal(unlist(daily$day), c("01", "02", "30", "31"))
  expect_equal(.era5_request_key(daily), "era5_d02efb9eba0ffc600db4cc5e30709741")
})
