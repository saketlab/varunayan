Release History
===============

Unreleased
----------

* ``era5ify_bbox``, ``era5ify_geojson`` and ``era5ify_point`` have a ``source``
  argument. ``"aws_s3"`` reads single-level analysis variables at 0.25 degrees
  from the public ``nsf-ncar-era5`` bucket, with no CDS account
  (``pip install varunayan[s3]``). The default, ``"auto"``, picks CDS or S3, and
  also uses S3 if the CDS queue is full.
* ERA5 and CMIP6 requests go to the CDS one at a time, because the CDS limits
  the queued requests per dataset.

v0.5.0 (2026-12-22)
-------------------

Changed results
~~~~~~~~~~~~~~~

Changes from 0.4.0:

* Daily and weekly ERA5 totals, maxima, minima and mean rates take each day
  from 01:00 to 00:00 UTC of the next day (same as ECMWF). Earlier,this was from 00:00
  to 23:00.
* Yearly means weigh each month by its days.
* Surface solar and thermal radiation downwards, total-sky and clear-sky direct
  solar radiation, downward UV radiation and northward gravity wave surface
  stress are summed.
* The ``*_since_previous_post_processing`` variables take the maximum or
  minimum when aggregated.
* Weekly IMD data uses ISO years: 1 January no longer joins the last week of
  the same year.

New features
~~~~~~~~~~~~

* CMIP6 projections from the Climate Data Store: ``cmip6_bbox``,
  ``cmip6_geojson``, ``cmip6_point``.
* NASA NEX-GDDP-CMIP6 daily projections, with no API key: ``nexgddp_bbox``,
  ``nexgddp_geojson``, ``nexgddp_point``, ``nexgddp_heat_stress``.
* MODIS 250 m, 16-day NDVI, EVI and NDBI, with no API key:
  ``modis_ndvi_point``, ``modis_ndvi_bbox``, ``modis_ndvi_geojson``.
* Live weather: ``get_current_weather`` picks the most local source for a place
  or your IP location (``get_location``). Single sources:
  ``get_weatherunion_stations``, ``get_weatherunion_weather``,
  ``get_metar_observations``, ``get_open_meteo_weather``.
* ``varunayan live`` and ``varunayan historical`` commands, as tables or JSON.
* ``accumulation="daily_mean"`` returns precipitation and other accumulated
  variables as mean daily amounts. The default, ``"total"``, gives period
  totals.
* ``export_parquet`` writes Parquet or GeoParquet. Install with
  ``pip install "varunayan[parquet]"``.
* ``plot_radial`` and ``plot_radial_hourly`` draw calendar and 24-hour clock
  plots.
* ``ndvi``, ``ndbi`` and ``evi`` for surface reflectance.
* New notebooks on the daily cycle, vegetation and climate projections.

Other changes
~~~~~~~~~~~~~

* Python and R share one cache, in the folder R uses or ``VARUNAYAN_CACHE_DIR``.
  IMD, CRU TS and HadEX3 files are kept between sessions. The cache functions
  cover every source.
* Daily and weekly ERA5 data at 0.25 degrees come from ECMWF's daily
  statistics, a 24th of the hourly download. Requests that the CDS refuses fall
  back to hourly data.
* ``era5ify_point`` uses the CDS time-series endpoint for hourly, daily and
  weekly single-level data. Otherwise it downloads only the 2 x 2 cells around
  the point.
* ``import varunayan`` no longer prompts for CDS credentials

v0.4.0 (2026-10-20)
-------------------

Breaking changes (the Python and R packages now give the same output):

* ``era5ify_bbox``, ``era5ify_geojson`` and ``era5ify_point`` return the grid
  in long format (``datetime, latitude, longitude, variable, value``), with
  temperatures in Celsius and precipitation in mm (``convert_units=True``).
  Monthly and yearly accumulated variables are totals. Use ``spatial_mean()``
  for a regional mean.
* ``era5ify_geojson(dist_features=...)`` is replaced by ``level="feature"``.
  The CLI option ``--dist-features`` is replaced by ``--level``.
* ``era5ify_point`` takes ``lat`` and ``lon`` and returns the nearest grid cell.
* ``save_raw`` is ``False`` by default.
* ``utci(temp_c, wind_speed, dewpoint_c, tmrt=None)`` and
  ``mean_radiant_temperature(temp_c, solar_radiation=None, wind_speed=None)``
  use the R arguments. ``calc_heat_indices(temp_c, dewpoint_c)`` returns a
  DataFrame.
* ``heat_index`` uses the NWS rule for the Rothfusz regression and ``humidex``
  uses the ECCC constant (1/273.15), as in R. WBGT and UTCI category labels
  are in sentence case.

New:

* Analysis functions: ``load_india_boundaries``, ``spatial_mean``,
  ``compare``, ``cross_correlation``, ``anomaly``, ``seasonal_cycle``,
  ``peak_month``, ``seasonal_stat``, ``regrid``,
  ``dewpoint_from_relative_humidity``.
* Plot functions: ``plot_map``, ``plot_series``, ``plot_dual_axis``,
  ``plot_ccf``, ``plot_scatter``, ``plot_bars``, ``plot_heatmap``.
* ``aggregate_to_polygons`` takes ``by`` and ``fill_empty``.
* Shared test cases in ``parity`` check that Python and R give the
  same results.

v0.3.0 (2026-06-27)
-------------------

* HadEX3 climate extremes (1901-2018) via ``hadex3_bbox``, ``hadex3_geojson``
* CRU TS v4.07 monthly grids (1901-2022) via ``cru_ts_bbox``, ``cru_ts_geojson``
* IMD gridded rainfall and temperature via ``imd_rainfall_bbox``, ``imd_temperature_bbox``, ``imd_rainfall_geojson``, ``imd_temperature_geojson``
* IMD station registry via ``get_imd_stations``
* Country-level ERA5 temperature via ``get_era5_country_temperature``
* Heat stress indices: UTCI, WBGT, Heat Index, Humidex, wet-bulb temperature, mean radiant temperature
* Risk category classifiers and ``calc_heat_indices`` convenience wrapper
* Spatial aggregation to administrative boundaries or custom polygons
* Download caching to skip redundant API calls
* Convenience helpers: ``daily_summary``, ``compute_wind_speed``, ``compute_heat_index``, ``compute_utci``
* Requires Python 3.10+ (dropped 3.9)
* Tests for heat stress, HadEX3, CRU TS, IMD, country aggregation
* Notebooks for heat stress, HadEX3, CRU TS, spatial aggregation, country temperature

v0.2.0 (2025-11-09)
-------------------

* Aggregation bug fixes
* Updated variable list

v0.1.1 (2025-10-15)
-------------------

* Fix cdsapi key input

v0.1.0 (2025-10-11)
-------------------

Initial release of varunayan.

Features
~~~~~~~~
- **Core functionality**: Download and process ERA5 climate data
- **Multiple input modes**: Support for GeoJSON files, bounding boxes, and point coordinates
- **Variable support**: All ERA5 single-level and pressure-level variables
- **Temporal aggregation**: Hourly, daily, weekly, monthly, and yearly frequencies
- **Spatial filtering**: Automatic filtering based on GeoJSON geometries
- **Command-line interface**: Full CLI with three processing modes
- **Python API**: Clean programmatic interface with era5ify_* functions

Data Processing
~~~~~~~~~~~~~~~
- Automatic sum variable adjustment for temporal aggregation
- CSV output with standardized column names
- Raw data preservation option


