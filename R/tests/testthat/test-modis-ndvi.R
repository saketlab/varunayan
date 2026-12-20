.mk_stac_item <- function(item_id, start_date, end_date, h = 25L, v = 7L) {
  list(
    id = item_id,
    properties = list(
      start_datetime = paste0(start_date, "T00:00:00.000000Z"),
      end_datetime = paste0(end_date, "T23:59:59.000000Z"),
      `modis:horizontal-tile` = h,
      `modis:vertical-tile` = v
    )
  )
}

.mk_point_payload <- function(values) {
  list(
    coordinates = list(77.5946, 12.9716),
    values = as.list(values),
    band_names = as.list(paste0(varunayan:::.MODIS_POINT_ASSETS, "_b1"))
  )
}

.mk_stats_payload <- function(ndvi_stats, evi_stats) {
  list(
    type = "Feature",
    properties = list(
      statistics = list(
        `250m_16_days_NDVI_b1` = ndvi_stats,
        `250m_16_days_EVI_b1` = evi_stats
      )
    )
  )
}

# answers each item from a function of its id and the request body
mock_items <- function(respond) {
  function(items, url, assets, body = NULL, timeout = 30) {
    lapply(items, function(meta) respond(meta$item_id, body))
  }
}

test_that("modis_ndvi_point filters satellites, scales bands, computes ndbi, and sorts causally", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())

  stac_page <- list(
    features = list(
      .mk_stac_item("MOD13Q1.A2024177.h25v07.061.2024195021538", "2024-06-25", "2024-07-10"),
      .mk_stac_item("MYD13Q1.A2024169.h25v07.061.2024186003354", "2024-06-17", "2024-07-02"),
      .mk_stac_item("MOD13Q1.A2024161.h25v07.061.2024178000001", "2024-06-09", "2024-06-24")
    ),
    links = list()
  )

  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      list(data = stac_page)
    },
    .modis_fetch_items = mock_items(function(id, body) {
      vals <- if (startsWith(id, "MOD13Q1.A2024177")) {
        c(5255, 2758, 2392, 829, 1)
      } else if (startsWith(id, "MYD13Q1.")) {
        c(4800, 2500, 2000, 1200, 0)
      } else {
        c(6000, 3200, 2500, 1000, 0)
      }
      list(data = .mk_point_payload(vals))
    })
  )

  terra <- suppressMessages(modis_ndvi_point(12.9716, 77.5946, "2024-06-01", "2024-07-01"))
  aqua <- suppressMessages(modis_ndvi_point(
    12.9716, 77.5946, as.Date("2024-06-01"), as.Date("2024-07-01"),
    satellite = "aqua"
  ))
  both <- suppressMessages(modis_ndvi_point(
    12.9716, 77.5946, "2024-06-01", "2024-07-01",
    satellite = "both"
  ))

  expected_cols <- c(
    "date", "start_date", "end_date", "latitude", "longitude",
    "ndvi", "evi", "ndbi", "pixel_reliability", "satellite", "tile", "item_id"
  )
  expect_identical(names(terra), expected_cols)
  expect_equal(nrow(terra), 2L)
  expect_s3_class(terra$date, "Date")
  expect_identical(format(terra$date, "%Y-%m-%d"), c("2024-06-24", "2024-07-10"))
  expect_identical(terra$date, terra$end_date)
  expect_equal(terra$ndvi[2], 0.5255)
  expect_equal(terra$evi[2], 0.2758)
  expect_equal(terra$ndbi[2], (0.0829 - 0.2392) / (0.0829 + 0.2392))
  expect_identical(terra$pixel_reliability[2], 1L)
  expect_identical(terra$tile[2], "h25v07")

  expect_equal(nrow(aqua), 1L)
  expect_identical(aqua$satellite, "aqua")
  expect_equal(aqua$ndvi, 0.48)
  expect_equal(aqua$ndbi, (0.12 - 0.20) / (0.12 + 0.20))

  expect_equal(nrow(both), 3L)
  expect_identical(format(both$date, "%Y-%m-%d"), c("2024-06-24", "2024-07-02", "2024-07-10"))
})

test_that("modis_ndvi_point handles fill values, 404 items, and pagination", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())

  post_calls <- 0L
  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      post_calls <<- post_calls + 1L
      if (post_calls == 1L) {
        list(
          data = list(
            features = list(.mk_stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10")),
            links = list(list(
              rel = "next",
              method = "POST",
              href = "https://planetarycomputer.microsoft.com/api/stac/v1/search",
              body = list(collections = list("modis-13Q1-061"), token = "next:p2")
            ))
          )
        )
      } else {
        list(
          data = list(
            features = list(
              .mk_stac_item("MOD13Q1.A2024161.h25v07.061.2", "2024-06-09", "2024-06-24"),
              .mk_stac_item("MOD13Q1.A2024145.h25v07.061.3", "2024-05-24", "2024-06-08")
            ),
            links = list()
          )
        )
      }
    },
    .modis_fetch_items = mock_items(function(id, body) {
      if (grepl("A2024145", id)) {
        return(list(data = NULL))
      }
      if (grepl("A2024161", id)) {
        return(list(data = .mk_point_payload(c(-3000, 12000, 0, -1000, -1))))
      }
      list(data = .mk_point_payload(c(-2500, 4000, 2000, 0, 3)))
    })
  )

  df <- modis_ndvi_point(12.97, 77.59, "2024-05-20", "2024-07-15", use_cache = FALSE)
  expect_equal(post_calls, 2L)
  expect_equal(nrow(df), 2L)
  expect_true(is.na(df$ndvi[1]))
  expect_true(is.na(df$evi[1]))
  expect_true(is.na(df$ndbi[1]))
  expect_true(is.na(df$pixel_reliability[1]))

  expect_true(is.na(df$ndvi[2]))
  expect_equal(df$evi[2], 0.4)
  expect_true(is.na(df$ndbi[2]))
  expect_identical(df$pixel_reliability[2], 3L)
})

test_that("modis_ndvi_point caches results and integrates with list_cache and cache_stats", {
  cache_dir <- withr::local_tempdir()
  withr::local_options(varunayan.cache_dir = cache_dir)

  stac_calls <- 0L
  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      stac_calls <<- stac_calls + 1L
      list(
        data = list(
          features = list(.mk_stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10")),
          links = list()
        )
      )
    },
    .modis_fetch_items = mock_items(function(id, body) {
      list(data = .mk_point_payload(c(5255, 2758, 2392, 829, 1)))
    })
  )

  first <- suppressMessages(modis_ndvi_point(12.9716, 77.5946, "2024-06-01", "2024-07-01"))
  second <- suppressMessages(modis_ndvi_point(12.9716, 77.5946, "2024-06-01", "2024-07-01"))
  expect_equal(stac_calls, 1L)
  expect_identical(first, second)

  listed <- suppressMessages(list_cache(source = "modis"))
  expect_equal(nrow(listed), 1L)
  expect_identical(listed$source, "modis")
  expect_equal(cache_stats()$n_modis, 1L)
})

test_that("modis_ndvi_bbox aggregates multiple tiles with pixel-count weights and pooled std", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())

  stac_page <- list(
    features = list(
      .mk_stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10", 25L, 7L),
      .mk_stac_item("MOD13Q1.A2024177.h25v06.061.2", "2024-06-25", "2024-07-10", 25L, 6L),
      .mk_stac_item("MYD13Q1.A2024169.h25v07.061.3", "2024-06-17", "2024-07-02", 25L, 7L)
    ),
    links = list()
  )

  calls <- 0L
  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      calls <<- calls + 1L
      list(data = stac_page)
    },
    .modis_fetch_items = mock_items(function(id, body) {
      calls <<- calls + 1L
      if (grepl("h25v07", id) && startsWith(id, "MOD")) {
        return(list(data = .mk_stats_payload(
          list(mean = 4000, median = 3900, std = 1000, min = 500, max = 8500, count = 100),
          list(mean = 2000, median = 1900, std = 600, min = 400, max = 5000, count = 100)
        )))
      }
      if (grepl("h25v06", id)) {
        return(list(data = .mk_stats_payload(
          list(mean = 6000, median = 6100, std = 2000, min = 900, max = 9500, count = 300),
          list(mean = 3200, median = 3100, std = 1000, min = 600, max = 7500, count = 300)
        )))
      }
      list(data = .mk_stats_payload(
        list(mean = 5000, median = 5000, std = 1200, min = 1000, max = 8000, count = 200),
        list(mean = 2500, median = 2500, std = 700, min = 500, max = 5500, count = 200)
      ))
    })
  )

  df <- suppressMessages(modis_ndvi_bbox(
    20.1, 19.9, 77.6, 77.5, "2024-06-15", "2024-07-10",
    satellite = "both"
  ))
  df_cached <- suppressMessages(MODISNDVIBbox(
    20.1, 19.9, 77.6, 77.5, "2024-06-15", "2024-07-10",
    satellite = "both"
  ))
  expect_equal(calls, 4L)
  expect_identical(df, df_cached)

  expected_cols <- c(
    "date", "start_date", "end_date", "ndvi_mean", "ndvi_median", "ndvi_std",
    "ndvi_min", "ndvi_max", "evi_mean", "evi_median", "evi_std",
    "pixel_count", "satellite"
  )
  expect_identical(names(df), expected_cols)
  expect_equal(nrow(df), 2L)
  expect_identical(df$satellite, c("aqua", "terra"))

  terra <- df[2, ]
  exp_mean <- (100 * 0.4 + 300 * 0.6) / 400
  exp_med <- (100 * 0.39 + 300 * 0.61) / 400
  exp_std <- sqrt((100 * (0.1^2 + (0.4 - exp_mean)^2) + 300 * (0.2^2 + (0.6 - exp_mean)^2)) / 400)
  expect_equal(terra$ndvi_mean, exp_mean)
  expect_equal(terra$ndvi_median, exp_med)
  expect_equal(terra$ndvi_std, exp_std)
  expect_equal(terra$ndvi_min, 0.05)
  expect_equal(terra$ndvi_max, 0.95)
  expect_equal(terra$evi_mean, (100 * 0.2 + 300 * 0.32) / 400)
  expect_identical(terra$pixel_count, 400L)
})

test_that("modis_ndvi_geojson reads union geometry and handles empty STAC results", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())

  p1 <- sf::st_polygon(list(rbind(c(77.5, 12.9), c(77.6, 12.9), c(77.6, 13.0), c(77.5, 13.0), c(77.5, 12.9))))
  p2 <- sf::st_polygon(list(rbind(c(77.6, 12.9), c(77.7, 12.9), c(77.7, 13.0), c(77.6, 13.0), c(77.6, 12.9))))
  gj_file <- withr::local_tempfile(fileext = ".geojson")
  sf::st_write(sf::st_sf(id = 1:2, geometry = sf::st_sfc(p1, p2, crs = 4326)), gj_file, quiet = TRUE)

  captured_bodies <- list()
  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      captured_bodies[[length(captured_bodies) + 1L]] <<- body
      list(
        data = list(
          features = list(.mk_stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10")),
          links = list()
        )
      )
    },
    .modis_fetch_items = mock_items(function(id, body) {
      captured_bodies[[length(captured_bodies) + 1L]] <<- body
      list(data = .mk_stats_payload(
        list(mean = 3720, median = 3511, std = 1566, min = 441, max = 8987, count = 2378),
        list(mean = 2195, median = 1974, std = 1027, min = 455, max = 7486, count = 2378)
      ))
    })
  )

  df <- suppressMessages(modis_ndvi_geojson(gj_file, "2024-06-01", "2024-07-01"))
  expect_equal(nrow(df), 1L)
  expect_equal(df$ndvi_mean, 0.372)
  expect_identical(df$pixel_count, 2378L)
  expect_true(captured_bodies[[1]]$intersects$type %in% c("Polygon", "MultiPolygon"))
  expect_identical(jsonlite::fromJSON(captured_bodies[[2]])$type, "Feature")

  # empty STAC still gives typed columns
  local_mocked_bindings(
    .modis_post_json = function(url, body, timeout = 30) {
      list(data = list(features = list(), links = list()))
    }
  )
  pt_empty <- modis_ndvi_point(12.97, 77.59, "2024-06-01", "2024-06-05", use_cache = FALSE)
  bb_empty <- modis_ndvi_bbox(13.0, 12.9, 77.6, 77.5, "2024-06-01", "2024-06-05", use_cache = FALSE)
  expect_equal(nrow(pt_empty), 0L)
  expect_equal(ncol(pt_empty), 12L)
  expect_equal(nrow(bb_empty), 0L)
  expect_equal(ncol(bb_empty), 13L)
})

test_that("modis_ndvi_* validates arguments", {
  expect_error(modis_ndvi_point(12.9, 77.5, "2024-06-01", "2024-07-01", satellite = "landsat"), "satellite")
  expect_error(modis_ndvi_point(12.9, 77.5, "2024-07-01", "2024-06-01"), "start_date")
  expect_error(modis_ndvi_point(12.9, 77.5, "bad-date", "2024-07-01"), "YYYY-MM-DD")
  expect_error(modis_ndvi_point(95, 77.5, "2024-06-01", "2024-07-01"), "latitude")
  expect_error(modis_ndvi_point(12.9, 200, "2024-06-01", "2024-07-01"), "longitude")
  expect_error(modis_ndvi_point(12.9, 77.5, "2024-06-01", "2024-07-01", timeout = 0), "timeout")
  expect_error(modis_ndvi_bbox(12, 13, 77.6, 77.5, "2024-06-01", "2024-07-01"), "north")
  expect_error(modis_ndvi_bbox(13, 12, 77.4, 77.5, "2024-06-01", "2024-07-01"), "east")
  expect_error(modis_ndvi_geojson("/nonexistent/file.geojson", "2024-06-01", "2024-07-01"), "not found")
})

test_that("MODIS items are retried after a server error, and not after a client error", {
  queue <- list()
  calls <- character()
  statuses <- list(a = c(503L, 200L), b = 200L, c = 404L)
  local_mocked_bindings(
    curl_fetch_multi = function(url, done, fail, pool, handle) {
      queue[[length(queue) + 1L]] <<- list(url = url, done = done)
    },
    multi_run = function(...) {
      while (length(queue)) {
        req <- queue[[1]]
        queue <<- queue[-1]
        id <- sub(".*item=([a-z]).*", "\\1", req$url)
        calls <<- c(calls, id)
        req$done(list(status_code = statuses[[id]][sum(calls == id)], content = charToRaw(sprintf('{"id":"%s"}', id))))
      }
    },
    .package = "curl"
  )
  items <- lapply(c("a", "b", "c"), function(id) list(item_id = id))
  out <- .modis_fetch_items(items, "http://localhost/x", "ndvi")
  expect_equal(lapply(out, function(o) o$data$id), list("a", "b", NULL))
  expect_equal(calls, c("a", "b", "c", "a"))

  calls <- character()
  statuses$b <- 400L
  expect_error(.modis_fetch_items(items[2], "http://localhost/x", "ndvi"), "400")
})
