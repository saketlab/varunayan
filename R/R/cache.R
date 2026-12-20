#' Get cache directory path
#'
#' The option `varunayan.cache_dir`, or else the environment variable
#' `VARUNAYAN_CACHE_DIR`, sets the directory. The default is
#' `tools::R_user_dir("varunayan", "cache")`. The Python package uses the same
#' default, so downloads made in one language are reused by the other.
#'
#' @param create Create the directory when it does not exist (default: TRUE)
#' @param ... Arguments for the main function (for use by aliases).
#' @return Character string with cache directory path
#' @export
#' @examples
#' get_cache_dir(create = FALSE)
get_cache_dir <- function(create = TRUE) {
  cache_dir <- getOption("varunayan.cache_dir")
  if (is.null(cache_dir)) {
    env <- Sys.getenv("VARUNAYAN_CACHE_DIR")
    cache_dir <- if (nzchar(env)) env else R_user_dir(package = "varunayan", which = "cache")
  }
  if (create && !dir.exists(paths = cache_dir)) {
    dir.create(path = cache_dir, recursive = TRUE, showWarnings = FALSE)
  }
  cache_dir
}

.CACHE_FILE_PATTERN <- "\\.(nc|grd|rds|zip)$"

.CACHE_SOURCES <- c("era5", "imd", "cru_ts", "hadex3", "cmip6", "nexgddp", "modis", "open_meteo")

.cache_source <- function(basenames) {
  pattern <- paste0("^(", paste(.CACHE_SOURCES, collapse = "|"), ")_.*")
  src <- sub(pattern, "\\1", basenames)
  ifelse(src == basenames, "unknown", src)
}

.source_cache_dir <- function(source) {
  path <- file.path(get_cache_dir(), match.arg(source, .CACHE_SOURCES))
  dir.create(path, recursive = TRUE, showWarnings = FALSE)
  path
}

# byte for byte as Python's source_cache_key
.source_cache_key <- function(fields) {
  src <- match.arg(fields$source, .CACHE_SOURCES)
  fmt <- function(v) {
    if (is.null(v)) {
      return("")
    }
    if (is.list(v)) {
      return(paste(vapply(v, fmt, ""), collapse = ","))
    }
    if (is.logical(v)) {
      return(paste(ifelse(v, "true", "false"), collapse = ","))
    }
    if (is.numeric(v)) {
      return(paste(sprintf("%.6f", as.numeric(v)), collapse = ","))
    }
    paste(as.character(v), collapse = ",")
  }
  keys <- sort(names(fields), method = "radix")
  text <- paste0(keys, "=", vapply(fields[keys], fmt, ""), collapse = ";")
  paste0(src, "_", digest::digest(text, algo = "md5", serialize = FALSE))
}

.cached_frame_path <- function(key) {
  file.path(.source_cache_dir(.cache_source(key)), paste0(key, ".json.gz"))
}

# typed columns in gzipped JSON, as Python's save_cached_frame
.save_cached_frame <- function(key, df) {
  columns <- lapply(names(df), function(n) {
    x <- df[[n]]
    type <- if (is.factor(x) || is.character(x)) {
      "string"
    } else if (inherits(x, "Date")) {
      "date"
    } else if (inherits(x, "POSIXct")) {
      "datetime"
    } else if (is.integer(x)) {
      "integer"
    } else if (is.double(x)) {
      "double"
    } else if (is.logical(x)) {
      "logical"
    } else {
      "string"
    }
    if (type == "datetime") x <- format(x, "%Y-%m-%dT%H:%M:%S", tz = "UTC")
    if (type %in% c("string", "date")) x <- as.character(x)
    list(name = jsonlite::unbox(n), type = jsonlite::unbox(type), values = x)
  })
  path <- .cached_frame_path(key)
  write <- function(tmp) .write_gz(jsonlite::toJSON(list(columns = columns), digits = I(17), na = "null"), tmp)
  if (.atomic_write(path, write)) invisible(path)
}

.write_gz <- function(text, path) {
  con <- gzfile(path, "w")
  on.exit(close(con))
  writeLines(text, con)
}

.atomic_write <- function(path, write) {
  tmp <- paste0(path, ".", Sys.getpid(), ".part")
  on.exit(unlink(tmp), add = TRUE)
  ok <- tryCatch(!isFALSE(write(tmp)) && file.rename(tmp, path), error = function(e) FALSE)
  if (!ok) warning("Cannot write the cache file: ", path, call. = FALSE)
  ok
}

.load_cached_frame <- function(key) {
  path <- .cached_frame_path(key)
  if (!file.exists(path)) {
    return(NULL)
  }
  tryCatch(.read_cached_frame(path), error = function(e) {
    warning("Ignoring an unreadable cache file ", path, ": ", conditionMessage(e), call. = FALSE)
    NULL
  })
}

.read_cached_frame <- function(path) {
  con <- gzfile(path, "r")
  on.exit(close(con))
  columns <- jsonlite::fromJSON(paste(readLines(con, warn = FALSE), collapse = "\n"),
    simplifyDataFrame = FALSE
  )$columns
  cast <- list(
    integer = as.integer, double = as.numeric, logical = as.logical, string = as.character,
    date = as.Date, datetime = function(x) as.POSIXct(x, format = "%Y-%m-%dT%H:%M:%S", tz = "UTC")
  )
  out <- lapply(columns, function(col) {
    # fromJSON already gives an atomic vector with NA for null
    cast[[col$type]](if (length(col$values)) col$values else character(0))
  })
  names(out) <- vapply(columns, `[[`, "", "name")
  as.data.frame(out, stringsAsFactors = FALSE, check.names = FALSE)
}

# files in the per-source directories, plus flat files from older versions
.cache_files <- function(source = NULL) {
  root <- get_cache_dir(create = FALSE)
  sources <- if (is.null(source)) .CACHE_SOURCES else tolower(source)
  files <- unlist(lapply(sources, function(src) {
    list.files(file.path(root, src), recursive = TRUE, full.names = TRUE)
  }))
  files <- files[!grepl("\\.(part|tmp)$", files)]
  legacy <- list.files(root, pattern = .CACHE_FILE_PATTERN, full.names = TRUE)
  legacy <- legacy[is.null(source) | .cache_source(basename(legacy)) %in% sources]
  data.frame(
    path = c(files, legacy),
    source = c(basename(dirname(files)), .cache_source(basename(legacy))),
    stringsAsFactors = FALSE
  )
}

#' Find if data is in the cache
#' @param cache_key Cache key to examine
#' @return Path to the cached file if the file exists. If not, NULL.
#' @keywords internal
check_cache <- function(cache_key) {
  root <- get_cache_dir(create = FALSE)
  # flat files are from versions before the per-source directories
  dirs <- c(file.path(root, .cache_source(cache_key)), root)
  cached_files <- list.files(
    path = dirs[dir.exists(dirs)],
    pattern = paste0("^", cache_key, ".*", .CACHE_FILE_PATTERN),
    full.names = TRUE
  )
  if (length(x = cached_files) > 0) cached_files[1] else NULL
}

#' List cached files
#'
#' @param source Filter by source: `"era5"`, `"imd"`, `"cru_ts"`, `"hadex3"`, `"cmip6"`, `"nexgddp"`, `"modis"`, `"open_meteo"`, or `NULL` for all
#' @return A data.frame with columns `file`, `source`, `size_mb` and `modified`, one row per cached file; zero rows if the cache is empty.
#' @export
#' @examples
#' list_cache()
list_cache <- function(source = NULL) {
  files <- .cache_files(source)
  if (nrow(files) == 0) {
    message("The cache has no files")
  }
  info <- file.info(files$path)
  result <- data.frame(
    file = basename(path = files$path),
    source = files$source,
    size_mb = round(x = info$size / 1024^2, digits = 2),
    modified = format(x = info$mtime, format = "%Y-%m-%d %H:%M:%S"),
    stringsAsFactors = FALSE
  )
  if (nrow(result) > 0) {
    message("The cache has ", nrow(x = result), " file(s), total: ", round(x = sum(result$size_mb), digits = 2), " MB")
  }
  result
}

#' Clear cache
#'
#' @param source Clear only `"era5"`, `"imd"`, `"cru_ts"`, `"hadex3"`, `"cmip6"`, `"nexgddp"`, `"modis"`, `"open_meteo"`, or `NULL` for all
#' @param older_than Remove files that are older than this number of days (NULL = all)
#' @param confirm Ask for confirmation (default: TRUE)
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, the number of files deleted.
#' @export
#' @examplesIf interactive()
#' # Remove cached ERA5 files older than 30 days
#' clear_cache(source = "era5", older_than = 30)
clear_cache <- function(source = NULL, older_than = NULL, confirm = TRUE) {
  files <- .cache_files(source)$path

  if (!is.null(x = older_than) && length(files) > 0) {
    age_days <- as.numeric(x = difftime(time1 = Sys.time(), time2 = file.info(files)$mtime, units = "days"))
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
#' @return A list with elements `location`, `exists` (logical), `n_files`, one
#'   `n_<source>` count per data source, `total_size_mb`, `oldest_file` and
#'   `newest_file`.
#' @export
#' @examples
#' cache_stats()
cache_stats <- function() {
  cache_dir <- get_cache_dir(create = FALSE)
  if (!dir.exists(paths = cache_dir)) {
    return(list(location = cache_dir, exists = FALSE, n_files = 0, total_size_mb = 0))
  }

  files <- .cache_files()
  if (nrow(files) == 0) {
    return(list(location = cache_dir, exists = TRUE, n_files = 0, total_size_mb = 0))
  }

  file_info <- file.info(files$path)
  counts <- table(factor(files$source, levels = .CACHE_SOURCES))

  c(
    list(location = cache_dir, exists = TRUE, n_files = nrow(files)),
    stats::setNames(as.list(as.vector(counts)), paste0("n_", .CACHE_SOURCES)),
    list(
      total_size_mb = round(x = sum(file_info$size) / 1024^2, digits = 2),
      oldest_file = format(x = min(file_info$mtime), format = "%Y-%m-%d %H:%M:%S"),
      newest_file = format(x = max(file_info$mtime), format = "%Y-%m-%d %H:%M:%S")
    )
  )
}

#' Show cache contents and statistics
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, a data.frame with columns `name`, `source`, `size_mb` and `mtime` describing cached files, or `NULL` if the cache is empty. Called mainly for its side effect of printing a summary as messages.
#' @export
#' @examples
#' show_cache_info()
show_cache_info <- function() {
  cache_dir <- get_cache_dir(create = FALSE)
  message("\n## Cache Information\n")
  message("Location: ", cache_dir)

  files <- .cache_files()
  if (nrow(files) == 0) {
    message("Cache is empty")
    return(invisible(x = NULL))
  }

  file_info <- file.info(files$path)
  file_info$name <- basename(path = files$path)
  file_info$source <- files$source
  file_info$size_mb <- round(x = file_info$size / 1024^2, digits = 2)

  message("The cache has ", nrow(x = file_info), " file(s), total: ", round(x = sum(file_info$size_mb), digits = 1), " MB\n")
  for (src in intersect(.CACHE_SOURCES, file_info$source)) {
    rows <- file_info$source == src
    message(src, ": ", sum(rows), " files (", round(x = sum(file_info$size_mb[rows]), digits = 1), " MB)")
  }

  invisible(x = file_info[, c("name", "source", "size_mb", "mtime")])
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
    list(file = "rain_2024.nc", dataset = "rainfall_0.25", desc = "Rainfall 0.25\u00B0 (2024)"),
    list(file = "tmax_2024.grd", dataset = "tmax_1.0", desc = "Max Temp 1.0\u00B0 (2024)"),
    list(file = "tmin_2024.grd", dataset = "tmin_1.0", desc = "Min Temp 1.0\u00B0 (2024)")
  )

  cached_files <- list()
  for (s in samples) {
    source_path <- file.path(sample_dir, s$file)
    if (!file.exists(source_path)) next

    existing <- .imd_cached(s$dataset, 2024L)
    if (!is.null(x = existing) && !force) {
      message(s$desc, ": already in the cache")
      cached_files[[s$desc]] <- existing
      next
    }

    cached_files[[s$desc]] <- .imd_store(source_path, s$dataset, 2024L)
    message(s$desc, ": cached")
  }

  if (length(x = cached_files) > 0) {
    message("Cached ", length(x = cached_files), " sample file(s)")
  }
  invisible(x = cached_files)
}
