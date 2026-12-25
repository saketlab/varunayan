# varunayan (development version)

* `era5ify_bbox()`, `era5ify_geojson()` and `era5ify_point()` have a `source`
  argument. `"aws_s3"` reads single-level analysis variables at 0.25 degrees
  from the public `nsf-ncar-era5` bucket, with no CDS account. The default,
  `"auto"`, picks CDS or S3, and also uses S3 if the CDS queue is full.
* ERA5 and CMIP6 requests go to the CDS one at a time, because the CDS limits
  the queued requests per dataset.
* When the CDS queue is full, ERA5 and CMIP6 downloads wait 60 seconds before
  each retry.
* CDS keys from `CDS_API_KEY` and `~/.cdsapirc` are set for the session only.
  `setup_cds_credentials()` works when the system keyring is locked.

# varunayan 0.5.0

## Changed results

Changes from 0.4.0:

* Daily ERA5 data uses all 24 hours of each day. Daily precipitation was the
  12:00 UTC hour alone.
* Daily and weekly ERA5 totals, maxima, minima and mean rates take each day
  from 01:00 to 00:00 UTC of the next day (same as ECMWF). Earlier, this was
  from 00:00 to 23:00.
* Monthly and yearly pressure-level data come from the monthly-means product,
  not daily 12:00 UTC samples.
* Pressure-level data keeps one row per level, with a `pressure_level` column.
* Yearly means weigh each month by its days.
* Surface solar and thermal radiation downwards, total-sky and clear-sky direct
  solar radiation, downward UV radiation and northward gravity wave surface
  stress are summed.
* Rates such as `mean_snowfall_rate` are averaged, not summed. The
  `*_since_previous_post_processing` variables take the maximum or minimum.
* Weekly IMD data is grouped into weeks starting on Monday, not months. An
  unknown `frequency` is an error.
* Monthly ERA5 ranges that start after the 28th keep their first month.
* `era5ify_bbox()` trims multi-chunk downloads to the bounding box.

## New features

* CMIP6 projections from the Climate Data Store: `cmip6_bbox()`,
  `cmip6_geojson()`, `cmip6_point()`.
* NASA NEX-GDDP-CMIP6 daily projections, with no API key: `nexgddp_bbox()`,
  `nexgddp_geojson()`, `nexgddp_point()`, `nexgddp_heat_stress()`.
* MODIS 250 m, 16-day NDVI, EVI and NDBI, with no API key:
  `modis_ndvi_point()`, `modis_ndvi_bbox()`, `modis_ndvi_geojson()`.
* Live weather: `get_current_weather()` picks the most local source for a place
  or your IP location (`get_location()`). Single sources:
  `weatherunion_stations()`, `weatherunion_weather()`, `metar_observations()`,
  `open_meteo_weather()`.
* `accumulation = "daily_mean"` returns precipitation and other accumulated
  variables as mean daily amounts. The default, `"total"`, gives period totals.
* `export_parquet()` writes Parquet or GeoParquet. Needs the arrow package.
* `plot_radial()` and `plot_radial_hourly()` draw calendar and 24-hour clock
  plots.
* `evi()`. `ndvi()`, `ndbi()` and `evi()` return `NaN` for a zero denominator
  (`NA` for `SpatRaster`).
* New articles on the daily cycle, climate projections and MODIS vegetation.

## Other changes

* R and Python share one cache, in `tools::R_user_dir("varunayan", "cache")` or
  `VARUNAYAN_CACHE_DIR`. Data cached by earlier versions is downloaded again;
  `clear_cache()` removes it. The cache functions cover every source.
* Daily and weekly ERA5 data at 0.25 degrees come from ECMWF's daily
  statistics, a 24th of the hourly download. Requests that the CDS refuses fall
  back to hourly data.
* `era5ify_point()` uses the CDS time-series endpoint for daily and weekly
  single-level data. Otherwise it downloads only the 2 x 2 cells around the
  point.
* A failed monthly-means request is an error and no longer falls back to daily
  12:00 UTC samples.
* `plot_map()`, `plot_bars()` and `plot_heatmap()` draw sequential palettes
  darkest at the highest value.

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
