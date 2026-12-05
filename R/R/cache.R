#' Get cache directory path
#'
#' Defaults to `tools::R_user_dir("varunayan", "cache")`. Set the option
#' `varunayan.cache_dir` to use a different directory.
#'
#' @param create Create the directory when it does not exist (default: TRUE)
#' @param ... Arguments for the main function (for use by aliases).
#' @return Character string with cache directory path
#' @export
#' @examples
#' get_cache_dir(create = FALSE)
get_cache_dir <- function(create = TRUE) {
  cache_dir <- getOption("varunayan.cache_dir", R_user_dir(package = "varunayan", which = "cache"))
  if (create && !dir.exists(paths = cache_dir)) {
    dir.create(path = cache_dir, recursive = TRUE, showWarnings = FALSE)
  }
  cache_dir
}

.CACHE_FILE_PATTERN <- "\\.(nc|grd|rds)$"

.CACHE_SOURCES <- c("era5", "imd", "cru_ts", "hadex3", "cmip6", "nexgddp")

.cache_source <- function(basenames) {
  pattern <- paste0("^(", paste(.CACHE_SOURCES, collapse = "|"), ")_.*")
  src <- sub(pattern, "\\1", basenames)
  ifelse(src == basenames, "unknown", src)
}

# prefix lets .cache_source() count the file; fields must include source
.source_cache_key <- function(fields) {
  src <- match.arg(fields$source, .CACHE_SOURCES)
  paste0(src, "_", digest::digest(fields, algo = "md5"))
}

#' Make a cache key for download parameters
#'
#' @param source Data source: "era5" or "imd"
#' @param variables Variable names
#' @param start_date Start date
#' @param end_date End date
#' @param area Bounding box for ERA5
#' @param resolution Spatial resolution
#' @param dataset_type For ERA5: "single" or "pressure"
#' @param var_type For IMD: "tmax", "tmin", or "rainfall"
#' @param pressure_levels Pressure levels for ERA5 pressure data
#' @param frequency Time step of the requested ERA5 data
#' @return Character string with cache key
#' @keywords internal
generate_cache_key <- function(source, variables = NULL, start_date, end_date,
                               area = NULL, resolution = NULL,
                               dataset_type = NULL, var_type = NULL,
                               pressure_levels = NULL, frequency = NULL) {
  components <- list(
    source = tolower(x = source),
    vars = if (!is.null(x = variables)) paste(sort(x = variables), collapse = "_") else NULL,
    start = format(x = as.Date(x = start_date), format = "%Y%m%d"),
    end = format(x = as.Date(x = end_date), format = "%Y%m%d"),
    bbox = if (!is.null(x = area)) paste(round(x = area, digits = 3), collapse = "_") else NULL,
    res = if (!is.null(x = resolution)) sprintf(fmt = "%.2f", resolution) else NULL,
    dtype = dataset_type,
    vtype = var_type,
    plevels = if (!is.null(x = pressure_levels)) paste(sort(x = pressure_levels), collapse = "_") else NULL,
    freq = frequency
  )
  components <- components[!vapply(X = components, FUN = is.null, FUN.VALUE = logical(1))]

  key_string <- paste(names(x = components), components, sep = "=", collapse = "&")
  cache_key <- digest(object = key_string, algo = "md5")
  prefix <- paste(components$source, components$start, components$end, sep = "_")
  paste0(prefix, "_", cache_key)
}

#' Find if data is in the cache
#' @param cache_key Cache key to examine
#' @return Path to the cached file if the file exists. If not, NULL.
#' @keywords internal
check_cache <- function(cache_key) {
  cache_dir <- get_cache_dir(create = FALSE)
  if (!dir.exists(paths = cache_dir)) {
    return(NULL)
  }

  cached_files <- list.files(
    path = cache_dir,
    pattern = paste0("^", cache_key, ".*", .CACHE_FILE_PATTERN),
    full.names = TRUE
  )
  if (length(x = cached_files) > 0) cached_files[1] else NULL
}

#' Save file to cache
#' @param file_path Path to the file to cache
#' @param cache_key Cache key for the file
#' @return Path to cached file
#' @keywords internal
save_to_cache <- function(file_path, cache_key) {
  if (!file.exists(file_path)) stop("File does not exist: ", file_path)

  cache_dir <- get_cache_dir(create = TRUE)
  ext <- file_ext(x = file_path)
  cache_file <- file.path(cache_dir, paste0(cache_key, ".", ext))
  # temp name: the cache file appears only when complete
  tmp_file <- tempfile(tmpdir = cache_dir, fileext = ".tmp")
  on.exit(unlink(tmp_file), add = TRUE)
  if (!file.copy(from = file_path, to = tmp_file) || !file.rename(tmp_file, cache_file)) {
    warning("Cannot write the cache file: ", cache_file, call. = FALSE)
    return(invisible(NULL))
  }
  message("Cached to: ", cache_file)
  cache_file
}

#' List cached files
#'
#' @param source Filter by source: "era5", "imd", "cru_ts", "hadex3", "cmip6", "nexgddp", or NULL for all
#' @return A data.frame with columns `file`, `source`, `size_mb` and `modified`, one row per cached file; zero rows if the cache is empty.
#' @export
#' @examples
#' list_cache()
list_cache <- function(source = NULL) {
  cache_dir <- get_cache_dir(create = FALSE)
  empty_df <- data.frame(
    file = character(), source = character(),
    size_mb = numeric(), modified = character()
  )

  if (!dir.exists(paths = cache_dir)) {
    message("Cache directory does not exist: ", cache_dir)
    return(empty_df)
  }

  files <- list.files(path = cache_dir, pattern = .CACHE_FILE_PATTERN, full.names = TRUE)
  if (length(x = files) == 0) {
    message("The cache has no files")
    return(empty_df)
  }

  file_info <- file.info(files)
  basenames <- basename(path = files)
  sources <- .cache_source(basenames)

  if (!is.null(x = source)) {
    keep <- sources == tolower(x = source)
    files <- files[keep]
    file_info <- file_info[keep, , drop = FALSE]
    sources <- sources[keep]
  }

  if (length(x = files) == 0) {
    message("No ", source, " files in cache")
    return(empty_df)
  }

  result <- data.frame(
    file = basename(path = files),
    source = sources,
    size_mb = round(x = file_info$size / 1024^2, digits = 2),
    modified = format(x = file_info$mtime, format = "%Y-%m-%d %H:%M:%S")
  )
  message("The cache has ", nrow(x = result), " file(s), total: ", round(x = sum(result$size_mb), digits = 2), " MB")
  result
}

#' Clear cache
#'
#' @param source Clear only "era5", "imd", "cru_ts", "hadex3", "cmip6", "nexgddp", or NULL for all
#' @param older_than Remove files that are older than this number of days (NULL = all)
#' @param confirm Ask for confirmation (default: TRUE)
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, the number of files deleted.
#' @export
#' @examplesIf interactive()
#' # Remove cached ERA5 files older than 30 days
#' clear_cache(source = "era5", older_than = 30)
clear_cache <- function(source = NULL, older_than = NULL, confirm = TRUE) {
  cache_dir <- get_cache_dir(create = FALSE)
  if (!dir.exists(paths = cache_dir)) {
    message("Cache directory does not exist")
    return(invisible(x = 0))
  }

  files <- list.files(path = cache_dir, pattern = .CACHE_FILE_PATTERN, full.names = TRUE)
  if (length(x = files) == 0) {
    message("No cached files to delete")
    return(invisible(x = 0))
  }

  # Filter by source
  if (!is.null(x = source)) {
    files <- files[grepl(pattern = paste0("^", tolower(x = source)), x = basename(path = files))]
  }

  # Filter by age
  if (!is.null(x = older_than)) {
    file_info <- file.info(files)
    age_days <- as.numeric(x = difftime(time1 = Sys.time(), time2 = file_info$mtime, units = "days"))
    files <- files[age_days > older_than]
  }

  if (length(x = files) == 0) {
    message("No files match the criteria")
    return(invisible(x = 0))
  }

  total_size_mb <- sum(file.info(files)$size) / 1024^2

  if (confirm) {
    message("The function will delete ", length(x = files), " file(s) (", round(x = total_size_mb, digits = 2), " MB)")
    response <- readline(prompt = "Are you sure? (yes/no): ")
    if (tolower(x = response) != "yes") {
      message("Canceled")
      return(invisible(x = 0))
    }
  }

  deleted <- sum(file.remove(files))
  message("Deleted ", deleted, " file(s) (", round(x = total_size_mb, digits = 2), " MB)")
  invisible(x = deleted)
}

#' Get cache statistics
#' @return A list with elements `exists` (logical), `n_files` and `total_size_mb`.
#' @export
#' @examples
#' cache_stats()
cache_stats <- function() {
  cache_dir <- get_cache_dir(create = FALSE)
  if (!dir.exists(paths = cache_dir)) {
    return(list(location = cache_dir, exists = FALSE, n_files = 0, total_size_mb = 0))
  }

  files <- list.files(path = cache_dir, pattern = .CACHE_FILE_PATTERN, full.names = TRUE)
  if (length(x = files) == 0) {
    return(list(location = cache_dir, exists = TRUE, n_files = 0, total_size_mb = 0))
  }

  file_info <- file.info(files)
  counts <- table(factor(.cache_source(basename(path = files)), levels = .CACHE_SOURCES))

  list(
    location = cache_dir,
    exists = TRUE,
    n_files = length(x = files),
    n_era5 = counts[["era5"]],
    n_imd = counts[["imd"]],
    n_cru_ts = counts[["cru_ts"]],
    n_hadex3 = counts[["hadex3"]],
    n_cmip6 = counts[["cmip6"]],
    n_nexgddp = counts[["nexgddp"]],
    total_size_mb = round(x = sum(file_info$size) / 1024^2, digits = 2),
    oldest_file = format(x = min(file_info$mtime), format = "%Y-%m-%d %H:%M:%S"),
    newest_file = format(x = max(file_info$mtime), format = "%Y-%m-%d %H:%M:%S")
  )
}

#' Show cache contents and statistics
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, a data.frame with columns `name`, `size_mb` and `mtime` describing cached files, or `NULL` if the cache is empty. Called mainly for its side effect of printing a summary as messages.
#' @export
#' @examples
#' show_cache_info()
show_cache_info <- function() {
  cache_dir <- get_cache_dir(create = FALSE)

  if (!dir.exists(paths = cache_dir)) {
    message("Cache directory does not exist yet: ", cache_dir)
    return(invisible(x = NULL))
  }

  message("\n## Cache Information\n")
  message("Location: ", cache_dir)

  files <- list.files(path = cache_dir, recursive = TRUE, full.names = TRUE)
  if (length(x = files) == 0) {
    message("Cache is empty")
    return(invisible(x = NULL))
  }

  file_info <- file.info(files)
  file_info$name <- basename(path = files)
  file_info$size_mb <- round(x = file_info$size / 1024^2, digits = 2)

  message("The cache has ", nrow(x = file_info), " file(s), total: ", round(x = sum(file_info$size_mb), digits = 1), " MB\n")

  # Divide the files by source
  imd_files <- file_info[grepl(pattern = "imd", x = file_info$name, ignore.case = TRUE), ]
  era5_files <- file_info[grepl(pattern = "era5", x = file_info$name, ignore.case = TRUE), ]

  if (nrow(x = imd_files) > 0) {
    message("IMD: ", nrow(x = imd_files), " files (", round(x = sum(imd_files$size_mb), digits = 1), " MB)")
  }
  if (nrow(x = era5_files) > 0) {
    message("ERA5: ", nrow(x = era5_files), " files (", round(x = sum(era5_files$size_mb), digits = 1), " MB)")
  }

  invisible(x = file_info[, c("name", "size_mb", "mtime")])
}

#' Fill the cache with sample IMD data
#'
#' Copies sample IMD data files to the cache for offline tests.
#'
#' @param force If TRUE, overwrite the cached files that exist (default: FALSE)
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, a named list of paths to the cached sample files, or `NULL` if no sample directory exists.
#' @export
#' @examplesIf interactive()
#' populate_sample_cache()
populate_sample_cache <- function(force = FALSE) {
  pkg_dir <- system.file(package = "varunayan")
  sample_dirs <- c(
    file.path(pkg_dir, "imd_samples"),
    file.path(getwd(), "imd_samples")
  )

  sample_dir <- NULL
  for (dir in sample_dirs) {
    if (dir.exists(paths = dir)) {
      sample_dir <- dir
      break
    }
  }

  if (is.null(x = sample_dir)) {
    warning("Cannot find the sample data directory")
    return(invisible(x = NULL))
  }

  message("The function puts sample IMD data in the cache...")

  samples <- list(
    list(file = "rain_2024.nc", var_type = "rainfall", res = 0.25, desc = "Rainfall 0.25\u00B0 (2024)"),
    list(file = "tmax_2024.grd", var_type = "tmax", res = 1.0, desc = "Max Temp 1.0\u00B0 (2024)"),
    list(file = "tmin_2024.grd", var_type = "tmin", res = 1.0, desc = "Min Temp 1.0\u00B0 (2024)")
  )

  cached_files <- list()
  for (s in samples) {
    source_path <- file.path(sample_dir, s$file)
    if (!file.exists(source_path)) next

    cache_key <- generate_cache_key(
      source = "imd", start_date = "2024-01-01", end_date = "2024-12-31",
      resolution = s$res, var_type = s$var_type
    )

    existing <- check_cache(cache_key = cache_key)
    if (!is.null(x = existing) && !force) {
      message(s$desc, ": already in the cache")
      cached_files[[s$desc]] <- existing
      next
    }

    cached_path <- save_to_cache(file_path = source_path, cache_key = cache_key)
    message(s$desc, ": cached")
    cached_files[[s$desc]] <- cached_path
  }

  if (length(x = cached_files) > 0) {
    message("Cached ", length(x = cached_files), " sample file(s)")
  }
  invisible(x = cached_files)
}
