#' Turn the downloaded ERA5 grid into the output of era5ify_*()
#'
#' Each grid cell is aggregated in time with the method of its variable (sum,
#' max, min or mean). Monthly and yearly rows are monthly means, except those of
#' the maximum and minimum variables, which are hourly. The monthly-means product
#' gives the mean daily value of an accumulated variable (for example
#' precipitation), so such values are multiplied by the number of days in the
#' month: monthly and yearly data are totals. A yearly mean weighs each month by
#' its days. The Python function `processing.grid_output.to_long_grid()` does
#' the same, and `parity/cases.json` checks that the two agree.
#'
#' @param data Long data frame: datetime, latitude, longitude, optional
#'   pressure_level, variable, value
#' @param frequency "hourly", "daily", "weekly", "monthly" or "yearly"
#' @param convert_units Convert Kelvin to Celsius and metres to mm
#' @param accumulation "total" or "daily_mean" (total / days with data) for
#'   accumulated variables
#' @return Data frame: datetime, latitude, longitude, (pressure_level),
#'   variable, value, and year (monthly, yearly) and month (monthly)
#' @noRd
era5_grid_output <- function(data, frequency, convert_units = TRUE,
                             accumulation = "total") {
  .check_accumulation(accumulation)
  dt <- data.table::as.data.table(data)
  dt[, datetime := as.POSIXct(datetime, tz = "UTC")]
  keys <- intersect(c("latitude", "longitude", "pressure_level"), names(dt))

  daily_mean <- accumulation == "daily_mean"
  vars <- unique(dt$variable)
  sums <- dt$variable %in% vars[is_sum_var(vars)]
  # days_: days a row covers, the weight of a mean and the divisor of daily_mean
  if (frequency %in% c("monthly", "yearly")) {
    means <- !dt$variable %in% .MONTHLY_MEANS_UNSUPPORTED
    dt[means, days_ := as.numeric(lubridate::days_in_month(datetime))]
    # a monthly mean of an accumulated variable is a mean daily amount
    dt[sums & means, value := value * days_]
    dt[is.na(value), days_ := NA_real_]
  } else if (frequency != "hourly" && daily_mean && any(sums)) {
    dt[sums, day_ := as.Date(datetime, tz = "UTC")]
    dt[sums, days_ := 1 / .N, by = c(keys, "variable", "day_")]
    dt[, day_ := NULL]
  }

  if (frequency != "hourly") {
    day <- as.Date(dt$datetime, tz = "UTC")
    d <- unique(day)
    start <- switch(frequency,
      daily = d,
      # Weeks start on Monday, as pandas "W-SUN" periods.
      weekly = d - (as.integer(format(d, "%u")) - 1L),
      monthly = as.Date(format(d, "%Y-%m-01")),
      yearly = as.Date(format(d, "%Y-01-01")),
      stop("Unknown frequency '", frequency, "'")
    )
    start <- as.POSIXct(format(start), tz = "UTC")
    dt[, datetime := start[match(day, d)]]
    if (!"days_" %in% names(dt)) dt[, days_ := NA_real_]
    methods <- vapply(vars, .aggregation_method, character(1))
    agg <- function(v, w, how) {
      if (all(is.na(v))) {
        return(NA_real_)
      }
      switch(how,
        sum = sum(v, na.rm = TRUE),
        max = max(v, na.rm = TRUE),
        min = min(v, na.rm = TRUE),
        # months weigh by their days in a year
        if (frequency == "yearly") stats::weighted.mean(v, w, na.rm = TRUE) else mean(v, na.rm = TRUE)
      )
    }
    dt <- dt[, list(value = agg(value, days_, methods[[.BY$variable]]), days_ = sum(days_, na.rm = TRUE)),
      by = c("datetime", keys, "variable")
    ]
    if (accumulation == "daily_mean") {
      sums <- methods[dt$variable] == "sum"
      dt[sums, value := value / days_]
    }
    dt[, days_ := NULL]
  }

  if (frequency %in% c("monthly", "yearly")) dt[, year := as.integer(format(datetime, "%Y"))]
  if (frequency == "monthly") dt[, month := as.integer(format(datetime, "%m"))]
  out <- as.data.frame(dt)
  if (convert_units) out <- convert_era5_units(out)

  front <- c("datetime", keys, "variable", "value")
  out <- out[c(front, setdiff(names(out), front))]
  out <- out[do.call(order, out[c("datetime", keys, "variable")]), , drop = FALSE]
  rownames(out) <- NULL
  out
}

.ACCUMULATIONS <- c("total", "daily_mean")

.check_accumulation <- function(accumulation) {
  if (!is.character(accumulation) || length(accumulation) != 1L ||
    !accumulation %in% .ACCUMULATIONS) {
    stop("accumulation must be one of: ", paste(.ACCUMULATIONS, collapse = ", "),
      call. = FALSE
    )
  }
  accumulation
}
