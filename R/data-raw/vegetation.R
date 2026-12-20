devtools::load_all("R")

sites <- list(
  "Bengaluru centre" = c(12.9757, 77.6050),
  "Mandya farmland" = c(12.55, 76.85)
)
points <- do.call(rbind, lapply(names(sites), function(site) {
  d <- modis_ndvi_point(sites[[site]][1], sites[[site]][2],
    "2023-01-01", "2023-12-31",
    satellite = "both"
  )
  d$site <- site
  d
}))
city <- modis_ndvi_bbox(13.10, 12.85, 77.75, 77.45, "2023-01-01", "2023-12-31")

saveRDS(list(points = points, city = city), "R/inst/extdata/vegetation.rds", compress = "xz")
