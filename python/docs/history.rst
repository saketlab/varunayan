Release History
===============

v0.5.0 (2026-12-05)
-------------------

* The cache is shared with the R package. The default directory is the one R's
  ``tools::R_user_dir("varunayan", "cache")`` gives (``VARUNAYAN_CACHE_DIR``
  overrides it), with one directory per source and the same file names and
  formats, so IMD, CRU TS, HadEX3, CMIP6, NEX-GDDP, MODIS and ERA5 data
  downloaded in one language is reused by the other. IMD, CRU TS and HadEX3 files are
  now kept between sessions.
* Daily and weekly ERA5 totals, maxima and minima take each day from 01:00 to
  00:00 of the next day, as ECMWF's daily statistics do: an hourly
  accumulation, mean rate or maximum since the previous post-processing
  covers the hour before its time step. Earlier versions gave each day 00:00
  to 23:00, one hour early. R does the same.
* Daily and weekly ERA5 data on the 0.25 degree grid come from ECMWF's daily
  statistics (``derived-era5-*-daily-statistics``), a 24th of the hourly data.
  CDS runs these one request at a time; a request it refuses or fails is
  downloaded as hourly data.
* Daily and weekly ``total_sky_direct_solar_radiation_at_surface``,
  ``clear_sky_direct_solar_radiation_at_surface``,
  ``downward_uv_radiation_at_the_surface`` and
  ``northward_gravity_wave_surface_stress`` are sums, as for the other
  accumulated variables. Each day of a ``mean_*`` rate or flux is 01:00 to
  00:00.
* Missing CDS credentials stop a run at once, without retries.
  ``~/.cdsapirc`` is written only when the credentials change.
* Monthly and yearly requests download every maximum and minimum "since
  previous post-processing" variable as hourly data, as in R, and no longer
  fail: the monthly-means product does not have them.
* GeoJSON bounds come from the coordinates, as in R; a stored ``bbox`` can be
  3-D or stale. Polygon filtering reads only the grid rows and columns it
  needs, and ``era5ify_bbox`` no longer writes a temporary GeoJSON file.
* ERA5 chunks are chosen as in R: hourly chunks are at most a year, and
  monthly chunks are whole years or the months of one year. Chunks are
  downloaded three at a time. A request that the CDS rejects as too large is
  split without retries.
* ERA5 downloads are cached by the exact CDS request, which R sends in the
  same form, so a repeated request is not sent to the CDS again
  (``use_cache=False`` turns this off).
* Monthly ERA5 requests ask for the months requested and no longer whole
  years. Pressure-level requests use the same format as single levels.
* ``era5ify_point`` downloads the 2 x 2 grid cells around the point and
  returns the one nearest cell. Daily and weekly single-level data come from
  the CDS time-series endpoint, as in R.
* Yearly means weigh each month by its days. Yearly frequency no longer uses
  the deprecated pandas ``"AS"`` alias.
* ``surface_solar_radiation_downwards`` and
  ``surface_thermal_radiation_downwards`` are summed as accumulated variables.
* A downloaded file is read as ZIP or NetCDF by its content, not its name.
* ``list_cache``, ``cache_stats``, ``show_cache_info`` and ``clear_cache``
  cover every source.
* Hourly ``era5ify_point`` data from the CDS time-series endpoint is cached,
  and shared with R. So is ``get_open_meteo_weather`` history once its last
  day is a week old.
* The ``*_since_previous_post_processing`` maximum and minimum variables take
  the maximum and minimum when aggregated, as in R.
* Weekly IMD data groups ISO weeks by ISO year: 1 January no longer joins the
  last week of the same year.
* NEX-GDDP downloads fetch four files at a time, and stop trying the NASA NCCS
  server after it fails to connect.
* New ``export_parquet``: writes a table to Parquet, or GeoParquet with
  ``geometry=True`` or a GeoDataFrame, with rows sorted by variable, time and
  place so that filtered reads skip most of the file. Install with
  ``pip install "varunayan[parquet]"``.
* New ``accumulation`` argument (``"total"`` or ``"daily_mean"``) in
  ``era5ify_*``, ``imd_rainfall_*``, ``aggregate_imd_by_frequency``,
  ``nexgddp_*`` and ``cmip6_*``. Weekly, monthly and yearly precipitation (and
  other accumulated variables) is the total over each period by default in all
  of them; ``"daily_mean"`` gives the mean daily amount (mm/day). NEX-GDDP and
  monthly CMIP6 precipitation are no longer mean daily rates.
* New ``get_weatherunion_stations`` and ``get_weatherunion_weather`` for Zomato
  Weather Union observations.
* New ``get_metar_observations`` (airport observations worldwide) and
  ``get_open_meteo_weather`` (current or hourly model weather). 
* New ``get_current_weather`` and ``get_location``: live weather from the most
  local source available, for a place or your IP location.
* New ``varunayan live`` and ``varunayan historical`` commands for your
  location (from your IP) or any place, as Rich tables or JSON. The ERA5
  commands use Rich summaries.
* ``import varunayan`` no longer sets up or prompts for CDS credentials; that
  happens at the first ERA5 download.
* HadEX3, CRU TS and IMD files are written atomically, so an interrupted
  download cannot be reused as a complete file.
* ERA5 extraction ignores files left by a crashed run, IMD downloads no longer
  retry client errors, and a corrupt cache index no longer breaks the cache.
* New ``plot_radial`` (radial calendar) and ``plot_radial_hourly`` (24-hour
  clock).
* ``era5ify_point`` gets hourly single-level data from the CDS time-series
  endpoint, as in R.
* Plots use an installed font with a bold face (Arial on macOS).
* New notebook ``07_diurnal_cycle``.
* New ``modis_ndvi_point``, ``modis_ndvi_bbox`` and ``modis_ndvi_geojson``:
  MODIS Terra and Aqua 250 m 16-day NDVI, EVI and NDBI from the Microsoft
  Planetary Computer, with no API key.
* CMIP6 requests go to the CDS three at a time, and MODIS requests four at a
  time.
* New ``ndvi``, ``ndbi`` and ``evi`` for surface reflectance, as in R.
* New notebook ``08_vegetation``.
* New notebook ``09_climate_projections``.
* Higher minimum versions: pandas 2.0, geopandas 1.0, numpy 1.23, shapely 2.0,
  xarray 2023.1, matplotlib 3.7, netCDF4 1.6.5, cdsapi 0.7.5, and pyarrow 14
  for the ``parquet`` extra. The package did not import with the old ones.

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


