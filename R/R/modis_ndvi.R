.MODIS_STAC_SEARCH_URL <- "https://planetarycomputer.microsoft.com/api/stac/v1/search"
.MODIS_DATA_API_BASE <- "https://planetarycomputer.microsoft.com/api/data/v1"
.MODIS_COLLECTION <- "modis-13Q1-061"
.MODIS_UA <- "varunayan"
.MODIS_SCALE_FACTOR <- 1e-4
.MODIS_VI_MIN_RAW <- -2000
.MODIS_VI_MAX_RAW <- 10000
.MODIS_REFL_MAX_RAW <- 10000
.MODIS_VALID_SATELLITES <- c("terra", "aqua", "both")

.MODIS_POINT_ASSETS <- c(
  "250m_16_days_NDVI",
  "250m_16_days_EVI",
  "250m_16_days_NIR_reflectance",
  "250m_16_days_MIR_reflectance",
  "250m_16_days_pixel_reliability"
)

.MODIS_STATS_ASSETS <- c(
  "250m_16_days_NDVI",
  "250m_16_days_EVI"
)

.modis_parse_iso_date <- function(value, name) {
  if (inherits(value, "Date") && length(value) == 1L && !is.na(value)) {
    return(format(value, "%Y-%m-%d"))
  }
  if (inherits(value, "POSIXt") && length(value) == 1L && !is.na(value)) {
    return(format(as.Date(value), "%Y-%m-%d"))
  }
  if (!is.character(value) || length(value) != 1L || is.na(value)) {
    stop(name, " must be a YYYY-MM-DD string or Date object", call. = FALSE)
  }
  trimmed <- trimws(value)
  if (!grepl("^\\d{4}-\\d{2}-\\d{2}$", trimmed)) {
    stop(sprintf("%s '%s' must be in YYYY-MM-DD format", name, value), call. = FALSE)
  }
  parsed <- as.Date(trimmed, format = "%Y-%m-%d")
  if (is.na(parsed) || format(parsed, "%Y-%m-%d") != trimmed) {
    stop(sprintf("%s '%s' must be in YYYY-MM-DD format", name, value), call. = FALSE)
  }
  trimmed
}

.modis_validate_common <- function(start_date, end_date, satellite, timeout) {
  start_iso <- .modis_parse_iso_date(start_date, "start_date")
  end_iso <- .modis_parse_iso_date(end_date, "end_date")
  if (start_iso > end_iso) {
    stop("start_date must be <= end_date", call. = FALSE)
  }
  if (!is.character(satellite) || length(satellite) != 1L || is.na(satellite) ||
    !tolower(satellite) %in% .MODIS_VALID_SATELLITES) {
    stop(
      sprintf(
        "satellite must be one of %s, got '%s'",
        paste(.MODIS_VALID_SATELLITES, collapse = ", "),
        as.character(satellite)[1]
      ),
      call. = FALSE
    )
  }
  if (!is.numeric(timeout) || length(timeout) != 1L || !is.finite(timeout) || timeout <= 0) {
    stop("timeout must be positive", call. = FALSE)
  }
  list(start_date = start_iso, end_date = end_iso, satellite = tolower(satellite))
}

.modis_validate_point <- function(latitude, longitude) {
  if (!is.numeric(latitude) || length(latitude) != 1L || !is.finite(latitude) ||
    latitude < -90 || latitude > 90) {
    stop("latitude must be between -90 and 90", call. = FALSE)
  }
  if (!is.numeric(longitude) || length(longitude) != 1L || !is.finite(longitude) ||
    longitude < -180 || longitude > 180) {
    stop("longitude must be between -180 and 180", call. = FALSE)
  }
  list(latitude = as.numeric(latitude), longitude = as.numeric(longitude))
}

.modis_validate_bbox <- function(north, south, east, west) {
  vals <- list(north = north, south = south, east = east, west = west)
  for (nm in names(vals)) {
    v <- vals[[nm]]
    if (!is.numeric(v) || length(v) != 1L || !is.finite(v)) {
      stop(nm, " must be a finite number", call. = FALSE)
    }
  }
  if (north < -90 || north > 90 || south < -90 || south > 90) {
    stop("north and south must be between -90 and 90", call. = FALSE)
  }
  if (east < -180 || east > 180 || west < -180 || west > 180) {
    stop("east and west must be between -180 and 180", call. = FALSE)
  }
  if (north <= south) {
    stop("north must be > south", call. = FALSE)
  }
  if (east <= west) {
    stop("east must be > west", call. = FALSE)
  }
  list(
    north = as.numeric(north),
    south = as.numeric(south),
    east = as.numeric(east),
    west = as.numeric(west)
  )
}

.modis_read_geojson_geometry <- function(geojson_file) {
  region_sf <- .read_region(geojson_file)
  if (nrow(region_sf) == 0L) {
    stop("GeoJSON file contains no geometries: ", geojson_file, call. = FALSE)
  }
  local_s2_off()
  union_geom <- sf::st_union(region_sf)
  tmp <- tempfile(fileext = ".geojson")
  on.exit(unlink(tmp), add = TRUE)
  sf::st_write(sf::st_sf(geometry = union_geom), tmp, driver = "GeoJSON", quiet = TRUE)
  parsed <- jsonlite::fromJSON(tmp, simplifyVector = FALSE)
  parsed$features[[1]]$geometry
}

.MODIS_TRIES <- 4L
# client errors that a retry cannot fix; 429 is a rate limit
.MODIS_FINAL_STATUS <- setdiff(400:499, 429L)

.modis_post_json <- function(url, body, timeout = 30) {
  .modis_response(httr::RETRY(
    "POST", url,
    body = jsonlite::toJSON(body, auto_unbox = TRUE, digits = NA),
    times = .MODIS_TRIES, terminate_on = .MODIS_FINAL_STATUS,
    httr::content_type_json(),
    httr::user_agent(.MODIS_UA),
    httr::timeout(timeout)
  ))
}

.modis_get_json <- function(url, timeout = 30) {
  .modis_response(httr::RETRY(
    "GET", url,
    times = .MODIS_TRIES, terminate_on = .MODIS_FINAL_STATUS,
    httr::user_agent(.MODIS_UA),
    httr::timeout(timeout)
  ))
}

.modis_response <- function(resp) {
  .modis_parse(httr::status_code(resp), httr::content(resp, as = "raw"))
}

# data is NULL for a 404
.modis_parse <- function(status, body) {
  if (status == 404L) {
    return(list(data = NULL))
  }
  httr::stop_for_status(status)
  text <- rawToChar(body)
  Encoding(text) <- "UTF-8"
  list(data = jsonlite::fromJSON(text, simplifyVector = FALSE))
}

.MODIS_WORKERS <- 4L

# one response per item, in order; a JSON body makes the requests POST
.modis_fetch_items <- function(items, url, assets, body = NULL, timeout = 30) {
  out <- vector("list", length(items))
  # multiplexing would make every request wait for the first connection
  pool <- curl::new_pool(multiplex = FALSE)
  todo <- seq_along(items)
  failed <- integer()
  last_error <- NULL
  retry_later <- function(i, msg) {
    failed <<- c(failed, i)
    last_error <<- msg
    send_next()
  }
  # sent as earlier ones finish; curl counts queue time towards the timeout
  send_next <- function() {
    if (length(todo) == 0L) {
      return(invisible())
    }
    i <- todo[1]
    todo <<- todo[-1]
    h <- curl::new_handle(useragent = .MODIS_UA, timeout = timeout)
    if (!is.null(body)) {
      curl::handle_setopt(h, copypostfields = body)
      curl::handle_setheaders(h, "Content-Type" = "application/json")
    }
    curl::curl_fetch_multi(
      httr::modify_url(url, query = .modis_asset_query(items[[i]]$item_id, assets)),
      done = function(r) {
        if (r$status_code == 429L || r$status_code >= 500L) {
          return(retry_later(i, paste("HTTP status", r$status_code)))
        }
        out[[i]] <<- .modis_parse(r$status_code, r$content)
        send_next()
      },
      fail = function(msg) retry_later(i, msg),
      pool = pool, handle = h
    )
  }
  for (attempt in seq_len(.MODIS_TRIES)) {
    if (attempt > 1L) Sys.sleep(2^(attempt - 2L))
    for (k in seq_len(.MODIS_WORKERS)) send_next()
    curl::multi_run(pool = pool)
    if (length(failed) == 0L) {
      return(out)
    }
    todo <- failed
    failed <- integer()
  }
  stop("The MODIS request failed: ", last_error, call. = FALSE)
}

.modis_asset_query <- function(item_id, assets) {
  c(
    list(collection = .MODIS_COLLECTION, item = item_id),
    as.list(stats::setNames(assets, rep("assets", length(assets))))
  )
}

.modis_item_satellite <- function(item_id) {
  if (startsWith(item_id, "MOD13Q1.")) {
    return("terra")
  }
  if (startsWith(item_id, "MYD13Q1.")) {
    return("aqua")
  }
  NULL
}

.modis_item_tile <- function(item_id, props) {
  h <- props[["modis:horizontal-tile"]]
  v <- props[["modis:vertical-tile"]]
  if (!is.null(h) && !is.null(v)) {
    return(sprintf("h%02dv%02d", as.integer(h), as.integer(v)))
  }
  m <- regmatches(item_id, regexpr("\\.h\\d{2}v\\d{2}\\.", item_id))
  if (length(m) == 1L && nzchar(m)) {
    return(gsub("^\\.|\\.$", "", m))
  }
  ""
}

.modis_parse_stac_item <- function(item, satellite) {
  item_id <- as.character(item$id %||% "")
  sat <- .modis_item_satellite(item_id)
  if (is.null(sat)) {
    return(NULL)
  }
  if (satellite != "both" && sat != satellite) {
    return(NULL)
  }
  props <- item$properties %||% list()
  raw_start <- props$start_datetime %||% props$datetime %||% ""
  raw_end <- props$end_datetime %||% raw_start
  start_str <- substr(as.character(raw_start), 1L, 10L)
  end_str <- substr(as.character(raw_end), 1L, 10L)
  if (!nzchar(start_str) || !nzchar(end_str)) {
    return(NULL)
  }
  list(
    item_id = item_id,
    satellite = sat,
    start_date = start_str,
    end_date = end_str,
    tile = .modis_item_tile(item_id, props)
  )
}

.modis_stac_search <- function(intersects, start_date, end_date, satellite, timeout) {
  payload <- list(
    collections = list(.MODIS_COLLECTION),
    intersects = intersects,
    datetime = sprintf("%sT00:00:00Z/%sT23:59:59Z", start_date, end_date),
    limit = 500L
  )
  res <- .modis_post_json(.MODIS_STAC_SEARCH_URL, body = payload, timeout = timeout)
  if (is.null(res$data)) {
    return(list())
  }
  page <- res$data
  current_body <- payload
  items <- list()
  seen_pages <- character()

  for (page_i in seq_len(100L)) {
    feats <- page$features %||% list()
    for (feat in feats) {
      parsed <- .modis_parse_stac_item(feat, satellite)
      if (!is.null(parsed)) {
        items[[length(items) + 1L]] <- parsed
      }
    }

    links <- page$links %||% list()
    next_link <- NULL
    for (lnk in links) {
      if (identical(lnk$rel, "next") && !is.null(lnk$href) && nzchar(lnk$href)) {
        next_link <- lnk
        break
      }
    }
    if (is.null(next_link)) {
      break
    }

    href <- as.character(next_link$href)
    method <- toupper(as.character(
      next_link$method %||% if (!is.null(next_link$body)) "POST" else "GET"
    ))
    next_body <- NULL
    if (method == "POST") {
      next_body <- next_link$body %||% list()
      if (isTRUE(next_link$merge)) {
        next_body <- utils::modifyList(current_body, next_body)
      }
      current_body <- next_body
    }
    sig <- paste0(href, "|", if (!is.null(next_body)) {
      jsonlite::toJSON(next_body, auto_unbox = TRUE, digits = NA)
    })
    if (sig %in% seen_pages) {
      break
    }
    seen_pages <- c(seen_pages, sig)
    next_res <- if (is.null(next_body)) {
      .modis_get_json(href, timeout = timeout)
    } else {
      .modis_post_json(href, body = next_body, timeout = timeout)
    }
    if (is.null(next_res$data)) {
      break
    }
    page <- next_res$data
  }

  items
}

.modis_to_num <- function(val) {
  if (is.null(val) || length(val) == 0L) {
    return(NA_real_)
  }
  num <- suppressWarnings(as.numeric(val[[1L]]))
  if (is.na(num) || !is.finite(num)) NA_real_ else num
}

.modis_scale_vi <- function(raw) {
  v <- .modis_to_num(raw)
  if (is.na(v) || v < .MODIS_VI_MIN_RAW || v > .MODIS_VI_MAX_RAW) {
    return(NA_real_)
  }
  v * .MODIS_SCALE_FACTOR
}

.modis_scale_reflectance <- function(raw) {
  v <- .modis_to_num(raw)
  if (is.na(v) || v <= 0 || v > .MODIS_REFL_MAX_RAW) {
    return(NA_real_)
  }
  v * .MODIS_SCALE_FACTOR
}

.modis_parse_reliability <- function(raw) {
  v <- .modis_to_num(raw)
  if (is.na(v)) {
    return(NA_integer_)
  }
  iv <- as.integer(round(v))
  if (iv < 0L) NA_integer_ else iv
}

.modis_extract_point_bands <- function(payload) {
  values <- payload$values %||% list()
  band_names <- payload$band_names
  mapped <- list()
  if (is.list(band_names) && length(band_names) == length(values)) {
    for (i in seq_along(values)) {
      nm <- sub("_b1$", "", as.character(band_names[[i]]))
      mapped[[nm]] <- values[[i]]
    }
  } else {
    n <- min(length(.MODIS_POINT_ASSETS), length(values))
    for (i in seq_len(n)) {
      mapped[[.MODIS_POINT_ASSETS[i]]] <- values[[i]]
    }
  }
  mapped
}

.modis_empty_point_df <- function() {
  data.frame(
    date = as.Date(character()),
    start_date = as.Date(character()),
    end_date = as.Date(character()),
    latitude = numeric(),
    longitude = numeric(),
    ndvi = numeric(),
    evi = numeric(),
    ndbi = numeric(),
    pixel_reliability = integer(),
    satellite = character(),
    tile = character(),
    item_id = character(),
    stringsAsFactors = FALSE
  )
}

.modis_empty_zonal_df <- function() {
  data.frame(
    date = as.Date(character()),
    start_date = as.Date(character()),
    end_date = as.Date(character()),
    ndvi_mean = numeric(),
    ndvi_median = numeric(),
    ndvi_std = numeric(),
    ndvi_min = numeric(),
    ndvi_max = numeric(),
    evi_mean = numeric(),
    evi_median = numeric(),
    evi_std = numeric(),
    pixel_count = integer(),
    satellite = character(),
    stringsAsFactors = FALSE
  )
}

.modis_find_band_stats <- function(statistics, asset) {
  if (!is.list(statistics) || length(statistics) == 0L) {
    return(NULL)
  }
  for (cand in c(paste0(asset, "_b1"), asset)) {
    if (!is.null(statistics[[cand]]) && is.list(statistics[[cand]])) {
      return(statistics[[cand]])
    }
  }
  nms <- names(statistics)
  hit <- nms[startsWith(nms, asset)]
  if (length(hit) > 0L && is.list(statistics[[hit[1L]]])) {
    return(statistics[[hit[1L]]])
  }
  NULL
}

.modis_combine_band_stats <- function(band_stats) {
  counts <- integer()
  entries <- list()
  for (entry in band_stats) {
    cnt <- .modis_to_num(entry$count)
    mean_raw <- .modis_to_num(entry$mean)
    if (!is.na(cnt) && cnt > 0 && !is.na(mean_raw)) {
      counts <- c(counts, as.integer(round(cnt)))
      entries[[length(entries) + 1L]] <- entry
    }
  }

  if (length(entries) == 0L) {
    return(list(
      mean = NA_real_, median = NA_real_, std = NA_real_,
      min = NA_real_, max = NA_real_, count = 0L
    ))
  }

  scaled <- function(stat) {
    vapply(entries, function(e) .modis_to_num(e[[stat]]) * .MODIS_SCALE_FACTOR, numeric(1))
  }
  weighted <- function(x) {
    ok <- !is.na(x)
    if (any(ok)) sum(counts[ok] * x[ok]) / sum(counts[ok]) else NA_real_
  }
  extreme <- function(x, f) if (all(is.na(x))) NA_real_ else f(x, na.rm = TRUE)

  means <- scaled("mean")
  stds <- scaled("std")
  std_mu <- weighted(ifelse(is.na(stds), NA_real_, means))
  list(
    mean = weighted(means),
    median = weighted(scaled("median")),
    std = sqrt(weighted(stds^2 + (means - std_mu)^2)),
    min = extreme(scaled("min"), min),
    max = extreme(scaled("max"), max),
    count = as.integer(sum(counts))
  )
}

.modis_fetch_zonal_stats <- function(geometry, start_date, end_date, satellite, timeout) {
  items <- .modis_stac_search(geometry, start_date, end_date, satellite, timeout)
  if (length(items) == 0L) {
    return(.modis_empty_zonal_df())
  }

  feature <- list(
    type = "Feature",
    geometry = geometry,
    properties = stats::setNames(list(), character(0))
  )
  # serialised once; a detailed polygon takes seconds
  feature <- jsonlite::toJSON(feature, auto_unbox = TRUE, digits = NA)
  stats_url <- paste0(.MODIS_DATA_API_BASE, "/item/statistics")

  grouped <- list()
  responses <- .modis_fetch_items(items, stats_url, .MODIS_STATS_ASSETS, body = feature, timeout = timeout)
  for (i in seq_along(items)) {
    meta <- items[[i]]
    res <- responses[[i]]
    if (is.null(res$data)) {
      next
    }
    statistics <- (res$data$properties %||% list())$statistics %||% list()
    ndvi_stat <- .modis_find_band_stats(statistics, "250m_16_days_NDVI")
    evi_stat <- .modis_find_band_stats(statistics, "250m_16_days_EVI")

    gkey <- paste(meta$start_date, meta$satellite, sep = "|")
    if (is.null(grouped[[gkey]])) {
      grouped[[gkey]] <- list(
        start_date = meta$start_date,
        end_date = meta$end_date,
        satellite = meta$satellite,
        ndvi = list(),
        evi = list()
      )
    }
    if (meta$end_date > grouped[[gkey]]$end_date) {
      grouped[[gkey]]$end_date <- meta$end_date
    }
    if (!is.null(ndvi_stat)) {
      grouped[[gkey]]$ndvi[[length(grouped[[gkey]]$ndvi) + 1L]] <- ndvi_stat
    }
    if (!is.null(evi_stat)) {
      grouped[[gkey]]$evi[[length(grouped[[gkey]]$evi) + 1L]] <- evi_stat
    }
  }

  if (length(grouped) == 0L) {
    return(.modis_empty_zonal_df())
  }

  rows <- lapply(grouped, function(bucket) {
    ns <- .modis_combine_band_stats(bucket$ndvi)
    es <- .modis_combine_band_stats(bucket$evi)
    data.frame(
      date = as.Date(bucket$end_date),
      start_date = as.Date(bucket$start_date),
      end_date = as.Date(bucket$end_date),
      ndvi_mean = ns$mean,
      ndvi_median = ns$median,
      ndvi_std = ns$std,
      ndvi_min = ns$min,
      ndvi_max = ns$max,
      evi_mean = es$mean,
      evi_median = es$median,
      evi_std = es$std,
      pixel_count = if (ns$count > 0L) ns$count else es$count,
      satellite = bucket$satellite,
      stringsAsFactors = FALSE
    )
  })
  df <- do.call(rbind, rows)
  df <- df[order(df$date, df$start_date, df$satellite), , drop = FALSE]
  rownames(df) <- NULL
  df
}

#' MODIS 250m 16-day vegetation indices for a point
#'
#' Fetches MODIS Collection 6.1 250m 16-day vegetation indices (`MOD13Q1` Terra
#' and/or `MYD13Q1` Aqua; combined 8-day cadence when `satellite = "both"`)
#' from the Microsoft Planetary Computer STAC and Data API. No API key is
#' required.
#'
#' @param latitude Point latitude in decimal degrees (-90 to 90).
#' @param longitude Point longitude in decimal degrees (-180 to 180).
#' @param start_date Start date (`"YYYY-MM-DD"` string or `Date`).
#' @param end_date End date (`"YYYY-MM-DD"` string or `Date`).
#' @param satellite Satellite selection: `"terra"` (`MOD13Q1`), `"aqua"`
#'   (`MYD13Q1`), or `"both"`.
#' @param use_cache If `TRUE`, read from and store results in the disk cache.
#' @param timeout Request timeout in seconds.
#' @param ... Arguments passed from the PascalCase alias.
#'
#' @return A `data.frame` with columns `date`, `start_date`, `end_date`,
#'   `latitude`, `longitude`, `ndvi`, `evi`, `ndbi`, `pixel_reliability`,
#'   `satellite`, `tile`, and `item_id`. `date` equals `end_date` of the
#'   16-day composite.
#'
#' @seealso [modis_ndvi_bbox()], [modis_ndvi_geojson()], [ndvi()], [evi()], [ndbi()]
#' @export
#' @examplesIf interactive()
#' df <- modis_ndvi_point(12.9716, 77.5946, "2024-06-01", "2024-07-01")
modis_ndvi_point <- function(latitude, longitude, start_date, end_date,
                             satellite = "terra", use_cache = TRUE,
                             timeout = 30) {
  common <- .modis_validate_common(start_date, end_date, satellite, timeout)
  pt <- .modis_validate_point(latitude, longitude)

  cache_key <- .source_cache_key(list(
    source = "modis",
    query = "point",
    latitude = pt$latitude,
    longitude = pt$longitude,
    start_date = common$start_date,
    end_date = common$end_date,
    satellite = common$satellite
  ))
  cached <- if (isTRUE(use_cache)) .load_cached_frame(cache_key)
  if (!is.null(cached)) {
    return(cached)
  }

  geom <- list(type = "Point", coordinates = list(pt$longitude, pt$latitude))
  items <- .modis_stac_search(
    geom, common$start_date, common$end_date, common$satellite, timeout
  )
  if (length(items) == 0L) {
    empty <- .modis_empty_point_df()
    if (isTRUE(use_cache)) .save_cached_frame(cache_key, empty)
    return(empty)
  }

  point_url <- sprintf(
    "%s/item/point/%s,%s",
    .MODIS_DATA_API_BASE,
    format(pt$longitude, digits = 15, trim = TRUE, scientific = FALSE),
    format(pt$latitude, digits = 15, trim = TRUE, scientific = FALSE)
  )

  rows <- list()
  responses <- .modis_fetch_items(items, point_url, .MODIS_POINT_ASSETS, timeout = timeout)
  for (i in seq_along(items)) {
    meta <- items[[i]]
    res <- responses[[i]]
    if (is.null(res$data)) {
      next
    }
    bands <- .modis_extract_point_bands(res$data)
    ndvi_val <- .modis_scale_vi(bands[["250m_16_days_NDVI"]])
    evi_val <- .modis_scale_vi(bands[["250m_16_days_EVI"]])
    nir_val <- .modis_scale_reflectance(bands[["250m_16_days_NIR_reflectance"]])
    mir_val <- .modis_scale_reflectance(bands[["250m_16_days_MIR_reflectance"]])
    ndbi_val <- ndbi(mir_val, nir_val)
    rel_val <- .modis_parse_reliability(bands[["250m_16_days_pixel_reliability"]])

    rows[[length(rows) + 1L]] <- data.frame(
      date = as.Date(meta$end_date),
      start_date = as.Date(meta$start_date),
      end_date = as.Date(meta$end_date),
      latitude = pt$latitude,
      longitude = pt$longitude,
      ndvi = ndvi_val,
      evi = evi_val,
      ndbi = ndbi_val,
      pixel_reliability = rel_val,
      satellite = meta$satellite,
      tile = meta$tile,
      item_id = meta$item_id,
      stringsAsFactors = FALSE
    )
  }

  df <- if (length(rows) == 0L) {
    .modis_empty_point_df()
  } else {
    out <- do.call(rbind, rows)
    out <- out[order(out$date, out$start_date, out$satellite, out$tile, out$item_id), , drop = FALSE]
    rownames(out) <- NULL
    out
  }

  if (isTRUE(use_cache)) .save_cached_frame(cache_key, df)
  df
}

#' MODIS 250m 16-day zonal vegetation statistics for a bounding box
#'
#' Fetches MODIS Collection 6.1 250m 16-day zonal NDVI and EVI statistics
#' (`MOD13Q1` Terra and/or `MYD13Q1` Aqua) over a bounding box from the
#' Microsoft Planetary Computer STAC and Data API. When multiple MODIS tiles
#' intersect the bounding box on the same composite date, statistics are
#' combined using pixel-count-weighted averages and pooled standard deviation.
#'
#' @param north Northern latitude boundary (-90 to 90).
#' @param south Southern latitude boundary (-90 to 90).
#' @param east Eastern longitude boundary (-180 to 180).
#' @param west Western longitude boundary (-180 to 180).
#' @param start_date Start date (`"YYYY-MM-DD"` string or `Date`).
#' @param end_date End date (`"YYYY-MM-DD"` string or `Date`).
#' @param satellite Satellite selection: `"terra"` (`MOD13Q1`), `"aqua"`
#'   (`MYD13Q1`), or `"both"`.
#' @param use_cache If `TRUE`, read from and store results in the disk cache.
#' @param timeout Request timeout in seconds.
#' @param ... Arguments passed from the PascalCase alias.
#'
#' @return A `data.frame` with columns `date`, `start_date`, `end_date`,
#'   `ndvi_mean`, `ndvi_median`, `ndvi_std`, `ndvi_min`, `ndvi_max`,
#'   `evi_mean`, `evi_median`, `evi_std`, `pixel_count`, and `satellite`.
#'
#' @seealso [modis_ndvi_point()], [modis_ndvi_geojson()]
#' @export
#' @examplesIf interactive()
#' df <- modis_ndvi_bbox(13.02, 12.95, 77.65, 77.55, "2024-06-01", "2024-07-01")
modis_ndvi_bbox <- function(north, south, east, west, start_date, end_date,
                            satellite = "terra", use_cache = TRUE,
                            timeout = 30) {
  common <- .modis_validate_common(start_date, end_date, satellite, timeout)
  bb <- .modis_validate_bbox(north, south, east, west)

  cache_key <- .source_cache_key(list(
    source = "modis",
    query = "bbox",
    north = bb$north,
    south = bb$south,
    east = bb$east,
    west = bb$west,
    start_date = common$start_date,
    end_date = common$end_date,
    satellite = common$satellite
  ))
  cached <- if (isTRUE(use_cache)) .load_cached_frame(cache_key)
  if (!is.null(cached)) {
    return(cached)
  }

  geom <- create_geojson_from_bbox(bb$north, bb$south, bb$east, bb$west)$geometry
  df <- .modis_fetch_zonal_stats(
    geom, common$start_date, common$end_date, common$satellite, timeout
  )
  if (isTRUE(use_cache)) .save_cached_frame(cache_key, df)
  df
}

#' MODIS 250m 16-day zonal vegetation statistics for a GeoJSON region
#'
#' Reads a GeoJSON file, dissolves multiple features into a single union
#' geometry in WGS84, and fetches MODIS Collection 6.1 250m 16-day zonal NDVI
#' and EVI statistics (`MOD13Q1` Terra and/or `MYD13Q1` Aqua) from the
#' Microsoft Planetary Computer STAC and Data API.
#'
#' @param geojson_file Path to a GeoJSON polygon file.
#' @param start_date Start date (`"YYYY-MM-DD"` string or `Date`).
#' @param end_date End date (`"YYYY-MM-DD"` string or `Date`).
#' @param satellite Satellite selection: `"terra"` (`MOD13Q1`), `"aqua"`
#'   (`MYD13Q1`), or `"both"`.
#' @param use_cache If `TRUE`, read from and store results in the disk cache.
#' @param timeout Request timeout in seconds.
#' @param ... Arguments passed from the PascalCase alias.
#'
#' @return A `data.frame` with columns `date`, `start_date`, `end_date`,
#'   `ndvi_mean`, `ndvi_median`, `ndvi_std`, `ndvi_min`, `ndvi_max`,
#'   `evi_mean`, `evi_median`, `evi_std`, `pixel_count`, and `satellite`.
#'
#' @seealso [modis_ndvi_point()], [modis_ndvi_bbox()]
#' @export
#' @examplesIf interactive()
#' region <- system.file("extdata", "region.geojson", package = "varunayan")
#' df <- modis_ndvi_geojson(region, "2024-06-01", "2024-07-01")
modis_ndvi_geojson <- function(geojson_file, start_date, end_date,
                               satellite = "terra", use_cache = TRUE,
                               timeout = 30) {
  common <- .modis_validate_common(start_date, end_date, satellite, timeout)
  geom <- .modis_read_geojson_geometry(geojson_file)

  cache_key <- .source_cache_key(list(
    source = "modis",
    query = "geojson",
    geometry_type = geom$type,
    coordinates = geom$coordinates,
    start_date = common$start_date,
    end_date = common$end_date,
    satellite = common$satellite
  ))
  cached <- if (isTRUE(use_cache)) .load_cached_frame(cache_key)
  if (!is.null(cached)) {
    return(cached)
  }

  df <- .modis_fetch_zonal_stats(
    geom, common$start_date, common$end_date, common$satellite, timeout
  )
  if (isTRUE(use_cache)) .save_cached_frame(cache_key, df)
  df
}
