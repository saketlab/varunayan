test_that("ndvi, ndbi, and evi work on numeric scalars and vectors", {
  expect_equal(ndvi(0.45, 0.08), (0.45 - 0.08) / (0.45 + 0.08))
  expect_equal(ndbi(0.30, 0.22), (0.30 - 0.22) / (0.30 + 0.22))
  expect_equal(
    evi(0.45, 0.08, 0.04),
    2.5 * (0.45 - 0.08) / (0.45 + 6.0 * 0.08 - 7.5 * 0.04 + 1.0)
  )

  v_ndvi <- ndvi(c(0.45, 0.0, NA_real_), c(0.08, 0.0, 0.1))
  expect_equal(v_ndvi[1], 0.37 / 0.53)
  expect_true(is.nan(v_ndvi[2]))
  expect_true(is.na(v_ndvi[3]))

  v_ndbi <- ndbi(c(0.30, 0.0), c(0.22, 0.0))
  expect_equal(v_ndbi[1], 0.08 / 0.52)
  expect_true(is.nan(v_ndbi[2]))

  # x/0 is NaN, not Inf
  expect_true(is.nan(evi(0.5, 0.1, 0.28)))
  expect_true(is.nan(evi(0.0, 0.0, 0.0, l = 0.0)))

  expect_equal(
    evi(0.4, 0.1, 0.05, g = 2.0, c1 = 5.0, c2 = 6.0, l = 0.5),
    2.0 * 0.3 / (0.4 + 0.5 - 0.3 + 0.5)
  )
})

test_that("ndvi, ndbi, and evi work on terra::SpatRaster layers", {
  r_nir <- terra::rast(nrows = 2, ncols = 2, vals = c(0.45, 0.0, 0.50, NA))
  r_red <- terra::rast(nrows = 2, ncols = 2, vals = c(0.08, 0.0, 0.10, 0.10))
  r_blue <- terra::rast(nrows = 2, ncols = 2, vals = c(0.04, 0.0, 0.28, 0.05))
  r_swir <- terra::rast(nrows = 2, ncols = 2, vals = c(0.30, 0.0, 0.25, 0.20))

  out_ndvi <- ndvi(r_nir, r_red)
  expect_s4_class(out_ndvi, "SpatRaster")
  vals_ndvi <- as.numeric(terra::values(out_ndvi))
  expect_equal(vals_ndvi[1], 0.37 / 0.53, tolerance = 1e-6)
  expect_true(is.na(vals_ndvi[2]))
  expect_true(is.na(vals_ndvi[4]))

  out_ndbi <- ndbi(r_swir, r_nir)
  expect_s4_class(out_ndbi, "SpatRaster")
  vals_ndbi <- as.numeric(terra::values(out_ndbi))
  expect_equal(vals_ndbi[1], (0.30 - 0.45) / (0.30 + 0.45), tolerance = 1e-6)
  expect_true(is.na(vals_ndbi[2]))

  out_evi <- evi(r_nir, r_red, r_blue)
  expect_s4_class(out_evi, "SpatRaster")
  vals_evi <- as.numeric(terra::values(out_evi))
  expect_equal(
    vals_evi[1],
    2.5 * (0.45 - 0.08) / (0.45 + 6.0 * 0.08 - 7.5 * 0.04 + 1.0),
    tolerance = 1e-6
  )
  expect_equal(vals_evi[2], 0.0, tolerance = 1e-6)
  expect_true(is.na(vals_evi[3])) # zero-denominator cell
  expect_true(is.na(vals_evi[4]))
})
