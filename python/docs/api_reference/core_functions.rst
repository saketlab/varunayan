Core Functions
==============

Main processing functions for downloading and processing ERA5 data.

.. autofunction:: varunayan.era5ify_geojson

.. autofunction:: varunayan.era5ify_bbox

.. autofunction:: varunayan.era5ify_point

.. autofunction:: varunayan.list_cmip6_variables

.. autofunction:: varunayan.list_cmip6_models

.. autofunction:: varunayan.list_cmip6_experiments

.. autofunction:: varunayan.cmip6_bbox

.. autofunction:: varunayan.cmip6_geojson

.. autofunction:: varunayan.cmip6_point

.. autofunction:: varunayan.list_nexgddp_variables

.. autofunction:: varunayan.list_nexgddp_models

.. autofunction:: varunayan.list_nexgddp_scenarios

.. autofunction:: varunayan.nexgddp_bbox

.. autofunction:: varunayan.nexgddp_geojson

.. autofunction:: varunayan.nexgddp_point

.. autofunction:: varunayan.nexgddp_heat_stress

.. autofunction:: varunayan.get_weatherunion_stations

.. autofunction:: varunayan.get_weatherunion_weather

.. autofunction:: varunayan.get_metar_observations

.. autofunction:: varunayan.get_open_meteo_weather

.. autofunction:: varunayan.get_current_weather

.. autofunction:: varunayan.get_location

.. autofunction:: varunayan.modis_ndvi_point

.. autofunction:: varunayan.modis_ndvi_bbox

.. autofunction:: varunayan.modis_ndvi_geojson
Cache and export
----------------

Downloads are cached under one directory per source. The R package uses the
same directory and file formats, so a download made in one language is reused
by the other. ``VARUNAYAN_CACHE_DIR`` sets the directory for both.

.. autofunction:: varunayan.get_cache_dir

.. autofunction:: varunayan.list_cache

.. autofunction:: varunayan.cache_stats

.. autofunction:: varunayan.clear_cache

.. autofunction:: varunayan.show_cache_info

.. autofunction:: varunayan.export_parquet
