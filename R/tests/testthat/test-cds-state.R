test_that("a timed-out CDS request is an error, not a result", {
  expect_null(.cds_result_path(NULL))
  expect_identical(.cds_result_path("a.nc"), "a.nc")
  expect_error(.cds_result_path(list(status = "running")), "Timeout")
})

test_that(".cache_download leaves no temporary file behind", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())
  src <- tempfile(fileext = ".rds")
  saveRDS(1, src)
  cached <- .cache_download(src, "era5_k")
  expect_identical(readRDS(cached), 1)
  expect_length(list.files(dirname(cached), pattern = "\\.(tmp|part)$"), 0)
})
