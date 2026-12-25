test_that(".cds_wait stops with the reason CDS gives", {
  local_cds_job("successful")
  expect_null(.cds_wait("https://cds.invalid/jobs/1", "k", 10))
  local_cds_job("rejected")
  expect_error(.cds_wait("https://cds.invalid/jobs/1", "k", 10), "been rejected: The job has been rejected: queue full")
  local_cds_job("failed")
  expect_error(.cds_wait("https://cds.invalid/jobs/1", "k", 10), "Request has failed")
  local_cds_job("running")
  expect_error(.cds_wait("https://cds.invalid/jobs/1", "k", -1), "Timeout", class = "cds_request_failed")
  local_mocked_bindings(status_code = function(x) 404L, .package = "httr")
  expect_error(.cds_wait("https://cds.invalid/jobs/1", "k", 10), "HTTP 404")
})

test_that(".wf_fetch deletes the job when it succeeds and when it fails", {
  deleted <- 0L
  f <- withr::local_tempfile(lines = "x")
  job <- list(
    get_url = function() "https://cds.invalid/jobs/1",
    download = function() NULL,
    get_file = function() f,
    delete = function() deleted <<- deleted + 1L
  )
  local_mocked_bindings(wf_request = function(...) job, wf_get_key = function(...) "k")
  local_cds_job("successful")
  expect_equal(.wf_fetch(list(), tempdir(), 10), f)
  local_cds_job("rejected")
  expect_error(.wf_fetch(list(), tempdir(), 10), "queue full")
  expect_equal(deleted, 2L)
})

test_that("a full queue waits 60 s, other failures 5 s", {
  expect_equal(.retry_wait("Maximum number queued requests for this dataset"), 60)
  expect_equal(.retry_wait("connection reset"), 5)
})

test_that(".cache_download leaves no temporary file behind", {
  withr::local_options(varunayan.cache_dir = withr::local_tempdir())
  src <- tempfile(fileext = ".rds")
  saveRDS(1, src)
  cached <- .cache_download(src, "era5_k")
  expect_identical(readRDS(cached), 1)
  expect_length(list.files(dirname(cached), pattern = "\\.(tmp|part)$"), 0)
})
