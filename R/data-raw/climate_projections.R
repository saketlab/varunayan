devtools::load_all("R")

mumbai <- list(latitude = 19.076, longitude = 72.878)
periods <- list(historical = c(2010, 2014), ssp585 = c(2046, 2050))

nex <- function(frequency, accumulation = "total") {
  do.call(rbind, lapply(names(periods), function(scenario) {
    yrs <- periods[[scenario]]
    nexgddp_point(c("pr", "tas"), scenario, "ACCESS-CM2", yrs[1], yrs[2],
      latitude = mumbai$latitude, longitude = mumbai$longitude,
      frequency = frequency, accumulation = accumulation
    )
  }))
}

daily <- nex("daily")
monthly <- nex("monthly")
monthly_daily_mean <- nex("monthly", "daily_mean")
cmip6 <- cmip6_point(
  c("precipitation", "near_surface_air_temperature"), "ssp5_8_5", "access_cm2",
  2046, 2050,
  latitude = mumbai$latitude, longitude = mumbai$longitude
)

saveRDS(
  list(daily = daily, monthly = monthly, monthly_daily_mean = monthly_daily_mean, cmip6 = cmip6),
  "R/inst/extdata/climate_projections.rds",
  compress = "xz"
)
