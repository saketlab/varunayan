# filters usually pick a variable, then a time window, then a place
.PARQUET_SORT_ORDER <- c(
  "variable", "model", "scenario", "experiment", "valid_time", "datetime", "date",
  "time", "year", "month", "day", "level", "pressure_level", "latitude", "longitude"
)

.GEOPARQUET_TYPES <- c(
  POINT = "Point", LINESTRING = "LineString", POLYGON = "Polygon",
  MULTIPOINT = "MultiPoint", MULTILINESTRING = "MultiLineString",
  MULTIPOLYGON = "MultiPolygon", GEOMETRYCOLLECTION = "GeometryCollection"
)

#' Export a table to Parquet or GeoParquet
#'
#' Sorted rows let readers skip the row groups that a filter excludes. Python's
#' `export_parquet()` writes the same files.
#'
#' @param data A data.frame or an sf object.
#' @param path Output file.
#' @param sort_by Columns to sort by. Default: those of `variable`, `model`,
#'   `scenario`, `experiment`, the time columns, `level`, `pressure_level`,
#'   `latitude` and `longitude` that `data` has, in that order.
#' @param geometry If `TRUE`, add point geometry from `longitude` and
#'   `latitude` and write GeoParquet. An sf object is always written as
#'   GeoParquet, in longitude and latitude (EPSG:4326).
#' @param row_group_size Rows in each row group.
#' @param ... Arguments for the main function (for use by aliases).
#' @return Invisibly, `path`.
#' @export
#' @examplesIf requireNamespace("arrow", quietly = TRUE)
#' grid <- data.frame(
#'   variable = "t2m", date = as.Date("2020-01-01") + 0:1,
#'   latitude = 19, longitude = 73, value = c(25, 26)
#' )
#' path <- export_parquet(grid, tempfile(fileext = ".parquet"), geometry = TRUE)
export_parquet <- function(data, path, sort_by = NULL, geometry = FALSE,
                           row_group_size = 100000L) {
  if (!requireNamespace("arrow", quietly = TRUE)) {
    stop("export_parquet() needs the arrow package: install.packages(\"arrow\")", call. = FALSE)
  }
  if (is.null(sort_by)) sort_by <- intersect(.PARQUET_SORT_ORDER, names(data))
  missing <- setdiff(sort_by, names(data))
  if (length(missing)) stop("Columns not in data: ", paste(missing, collapse = ", "), call. = FALSE)
  if (length(sort_by)) {
    # radix sorts text bytewise, as pandas does
    data <- data[do.call(order, c(unname(lapply(sort_by, function(k) data[[k]])), method = "radix")), , drop = FALSE]
  }
  rownames(data) <- NULL

  if (!inherits(data, "sf") && !isTRUE(geometry)) {
    arrow::write_parquet(data, path, chunk_size = row_group_size)
    return(invisible(path))
  }
  if (!inherits(data, "sf")) {
    # an empty table warns that its bbox is infinite
    data <- suppressWarnings(sf::st_as_sf(data,
      coords = c("longitude", "latitude"), crs = 4326, remove = FALSE, na.fail = FALSE
    ))
  } else if (!is.na(sf::st_crs(data)) && sf::st_crs(data) != sf::st_crs(4326)) {
    data <- sf::st_transform(data, 4326)
  }

  types <- unname(.GEOPARQUET_TYPES[unique(as.character(sf::st_geometry_type(data)))])
  # omitting crs means OGC:CRS84, longitude and latitude on WGS84
  column <- list(encoding = "WKB", geometry_types = as.list(types[!is.na(types)]))
  bbox <- as.numeric(sf::st_bbox(data))
  if (all(is.finite(bbox))) column$bbox <- bbox
  geo <- list(version = "1.1.0", primary_column = "geometry", columns = list(geometry = column))
  wkb <- unclass(sf::st_as_binary(sf::st_geometry(data)))
  table <- arrow::arrow_table(sf::st_drop_geometry(data))
  table <- table$AddColumn(table$num_columns, arrow::field("geometry", arrow::binary()), arrow::chunked_array(wkb, type = arrow::binary()))
  table$metadata$geo <- as.character(jsonlite::toJSON(geo, auto_unbox = TRUE, digits = NA))
  arrow::write_parquet(table, path, chunk_size = row_group_size)
  invisible(path)
}
