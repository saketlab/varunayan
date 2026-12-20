# varunayan 0.5.0

* The cache is shared with the Python package. Both use
  `tools::R_user_dir("varunayan", "cache")` (or `VARUNAYAN_CACHE_DIR`), keep
  one directory per source, and use the same file names and formats, so IMD,
  CRU TS, HadEX3, CMIP6, NEX-GDDP, MODIS and ERA5 data downloaded in one
  language is reused by the other. CRU TS and HadEX3 now cache the downloaded
  NetCDF file and read it on each call. Entries from earlier versions are
  downloaded again; `clear_cache()` removes them.
* ERA5 downloads are cached by the exact CDS request, which Python sends in
  the same form.
* `list_cache()`, `cache_stats()`, `show_cache_info()` and `clear_cache()`
  cover every source.
* Hourly `era5ify_point()` data from the CDS time-series endpoint is cached,
  and shared with Python. So is `open_meteo_weather()` history once its last
  day is a week old.
* Daily ERA5 data comes from all 24 hours of each day, as in Python, and
  daily precipitation is no longer the 12:00 UTC hour alone. Daily data cached
  by earlier versions is downloaded again.
* Monthly and yearly pressure-level data come from the monthly-means product,
  as in Python, and are no longer daily 12:00 UTC samples.
* Variables are matched to their aggregation by their whole name, as in
  Python. Rates such as `mean_snowfall_rate` are averaged and no longer summed.
  The `*_since_previous_post_processing` maximum and minimum variables take
  the maximum and minimum.
* `aggregate_imd_by_frequency()` and the `imd_*()` functions aggregate
  `frequency = "weekly"` to weeks starting on Monday, no longer to months. An
  unknown frequency is an error.
* New `export_parquet()`: writes a table to Parquet, or GeoParquet with
  `geometry = TRUE` or an sf object, with rows sorted by variable, time and
  place so that filtered reads skip most of the file. Needs the arrow package.
* New `accumulation` argument (`"total"` or `"daily_mean"`) in `era5ify_*()`,
  `imd_rainfall_*()`, `aggregate_imd_by_frequency()`, `nexgddp_*()` and
  `cmip6_*()`. Weekly, monthly and yearly precipitation (and other
  accumulated variables) is the total over each period by default in all of
  them; `"daily_mean"` gives the mean daily amount (mm/day). NEX-GDDP and
  monthly CMIP6 precipitation are no longer mean daily rates.
* Added `weatherunion_stations()` and `weatherunion_weather()` for Zomato
  Weather Union observations.
* Added `metar_observations()` (airport observations worldwide) and
  `open_meteo_weather()` (current or hourly model weather). 
* Added `get_current_weather()` and `get_location()`: live weather from the
  most local source available, for a place or your IP location.
* Daily and weekly ERA5 totals, maxima and minima take each day from 01:00 to
  00:00 of the next day, as ECMWF's daily statistics do: an hourly
  accumulation, mean rate or maximum since the previous post-processing
  covers the hour before its time step. Earlier versions gave each day 00:00
  to 23:00, one hour early. Python does the same.
* Daily and weekly ERA5 data on the 0.25 degree grid come from ECMWF's daily
  statistics (`derived-era5-*-daily-statistics`), a 24th of the hourly data.
  CDS runs these one request at a time; a request it refuses or fails is
  downloaded as hourly data.
* ERA5 data that the CDS sends as a ZIP is reused from the cache.
* `era5ify_point()` stops at once if there are no CDS credentials.
* Daily and weekly `total_sky_direct_solar_radiation_at_surface`,
  `clear_sky_direct_solar_radiation_at_surface`,
  `downward_uv_radiation_at_the_surface` and
  `northward_gravity_wave_surface_stress` are sums, as for the other
  accumulated variables. Each day of a `mean_*` rate or flux is 01:00 to
  00:00.
* Monthly and yearly requests download every maximum and minimum "since
  previous post-processing" variable (2 m temperature, 10 m wind gust and
  precipitation rate) as hourly data: the monthly-means product does not have
  them.
* `era5ify_geojson()` reads the GeoJSON file once. A ZIP from CDS is read
  file by file, without a merged copy.
* Monthly ERA5 requests ask for the months requested and no longer whole
  years. The first month of a range that starts after the 28th is no longer
  dropped.
* `era5ify_bbox()` trims multi-chunk downloads to the bounding box, as it
  did single ones.
* Pressure-level data keeps one row per level, with a `pressure_level`
  column.
* `era5ify_point()` downloads the 2 x 2 grid cells around the point and
  returns the one nearest cell. Daily and weekly single-level data come from
  the CDS time-series endpoint.
* ERA5 chunks are downloaded three at a time (option
  `varunayan.cds_workers`). Hourly chunks are at most a year. A request that
  the CDS rejects as too large is split without retries.
* Monthly and yearly requests that include maximum or minimum variables
  download those as hourly data and the other variables from the
  monthly-means product.
* Yearly means weigh each month by its days.
* `surface_solar_radiation_downwards` and
  `surface_thermal_radiation_downwards` are summed as accumulated variables.
* A failed monthly-means request is an error, as in Python, and no longer
  falls back to daily 12:00 UTC samples.
* Added `plot_radial()` and `plot_radial_hourly()` 
* `plot_map()`, `plot_bars()` and `plot_heatmap()` draw sequential palettes
  darkest at the highest value, as in Python.
* New article "The daily cycle: Mumbai and Bengaluru".
* New article "Climate projections: NEX-GDDP-CMIP6 and CMIP6".
* Added `modis_ndvi_point()`, `modis_ndvi_bbox()` and `modis_ndvi_geojson()`:
  MODIS Terra and Aqua 250 m 16-day NDVI, EVI and NDBI from the Microsoft
  Planetary Computer, with no API key.
* CMIP6 requests go to the CDS three at a time (option
  `varunayan.cds_workers`), and MODIS requests four at a time.
* Added `evi()`. `ndvi()`, `ndbi()` and `evi()` return `NaN` for a zero
  denominator (`NA` for `SpatRaster`).
* New article "Vegetation from MODIS".

# varunayan 0.4.0

* Initial CRAN submission.

* New analysis functions: 
  `load_india_boundaries()`, `spatial_mean()`, `compare()`,
  `cross_correlation()`, `anomaly()`, `seasonal_cycle()`, `peak_month()`,
  `seasonal_stat()`, `regrid()` and `dewpoint_from_relative_humidity()`.
* New ggplot2 plot functions: `plot_map()`, `plot_series()`,
  `plot_dual_axis()`, `plot_ccf()`, `plot_scatter()`, `plot_bars()` and
  `plot_heatmap()`.
* `era5ify_*()` with `frequency = "monthly"` or `"yearly"` return totals for
  accumulated variables such as precipitation (they returned the mean daily
  value), and always have `year` (and `month`) columns.
* `era5ify_point()` snaps its download box to the 0.25 degree grid, so the
  nearest cell is a true ERA5 grid point.
* `era5ify_*()` with `frequency = "yearly"` download the ERA5 monthly-means
  product, as in the Python package. Before, they downloaded one value at
  12:00 for each day.
* Shared test cases in `parity` check that R and Python give the same
  results.
