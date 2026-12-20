export_fx_grid <- function() {
  data.frame(
    longitude = c(73, 72, 73, 72), latitude = c(19, 19, 18, 18),
    date = as.Date(c("2020-01-02", "2020-01-01", "2020-01-02", "2020-01-01")),
    variable = c("t2m", "t2m", "tp", "t2m"), value = c(1, 2, 3, 4)
  )
}

test_that("export_parquet sorts rows by variable, time and place", {
  skip_if_not_installed("arrow")
  path <- withr::local_tempfile(fileext = ".parquet")
  expect_equal(export_parquet(export_fx_grid(), path, row_group_size = 2L), path)
  back <- as.data.frame(arrow::read_parquet(path))
  expect_equal(back$variable, c("t2m", "t2m", "t2m", "tp"))
  expect_equal(back$value, c(4, 2, 1, 3))
  expect_equal(arrow::ParquetFileReader$create(path)$num_row_groups, 2L)
  expect_error(export_parquet(export_fx_grid(), path, sort_by = "nope"), "Columns not in data: nope")
})

test_that("export_parquet writes GeoParquet points", {
  skip_if_not_installed("arrow")
  path <- withr::local_tempfile(fileext = ".parquet")
  export_parquet(export_fx_grid(), path, sort_by = "value", geometry = TRUE)
  table <- arrow::read_parquet(path, as_data_frame = FALSE)
  geo <- jsonlite::fromJSON(table$metadata$geo)
  expect_equal(geo$primary_column, "geometry")
  expect_equal(geo$columns$geometry$encoding, "WKB")
  expect_equal(geo$columns$geometry$geometry_types, "Point")
  expect_equal(geo$columns$geometry$bbox, c(72, 18, 73, 19))
  back <- as.data.frame(table)
  expect_equal(back$value, c(1, 2, 3, 4))
  pts <- sf::st_as_sfc(structure(as.list(back$geometry), class = "WKB"))
  expect_equal(sf::st_coordinates(pts)[, "X"], c(73, 72, 73, 72))
})

test_that("export_parquet writes an sf object in longitude and latitude", {
  skip_if_not_installed("arrow")
  path <- withr::local_tempfile(fileext = ".parquet")
  utm <- sf::st_transform(sf::st_as_sf(export_fx_grid(), coords = c("longitude", "latitude"), crs = 4326), 32643)
  export_parquet(utm, path)
  back <- as.data.frame(arrow::read_parquet(path))
  pts <- sf::st_as_sfc(structure(as.list(back$geometry), class = "WKB"))
  expect_equal(sf::st_coordinates(pts)[, "Y"], c(19, 18, 19, 18), tolerance = 1e-6)
})

test_that("GeoParquet export handles empty tables and missing coordinates", {
  skip_if_not_installed("arrow")
  grid <- data.frame(variable = "t2m", latitude = c(19, NA), longitude = c(73, NA), value = 1:2)
  path <- export_parquet(grid, tempfile(fileext = ".parquet"), geometry = TRUE)
  expect_equal(nrow(arrow::read_parquet(path)), 2L)
  empty <- export_parquet(grid[0, ], tempfile(fileext = ".parquet"), geometry = TRUE)
  geo <- jsonlite::fromJSON(arrow::read_parquet(empty, as_data_frame = FALSE)$metadata$geo)
  expect_null(geo$columns$geometry$bbox)
})
