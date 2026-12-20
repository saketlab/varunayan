"""MODIS 250m 16-day vegetation indices (NDVI, EVI, NDBI) via Planetary Computer."""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union, cast

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from shapely.geometry import mapping as shapely_mapping
from urllib3.util.retry import Retry

from . import cache as _cache
from ._geo_utils import read_region, validate_bbox, validate_point
from .spectral import ndbi as _calc_ndbi
from .util.geojson_utils import create_geojson_from_bbox

logger = logging.getLogger(__name__)

STAC_SEARCH_URL = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
DATA_API_BASE = "https://planetarycomputer.microsoft.com/api/data/v1"
MODIS_COLLECTION = "modis-13Q1-061"

_UA = "varunayan"
_WORKERS = 4
# keeps connections open between requests
_SESSION = requests.Session()
_SESSION.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            # the POST requests only read data
            allowed_methods=("GET", "POST"),
            raise_on_status=False,
        )
    ),
)
_SCALE_FACTOR = 1e-4
_VI_MIN_RAW = -2000.0
_VI_MAX_RAW = 10000.0
_REFL_MAX_RAW = 10000.0
_VALID_SATELLITES = ("terra", "aqua", "both")
_TILE_RE = re.compile(r"\.(h\d{2}v\d{2})\.")

_POINT_ASSETS: Tuple[str, ...] = (
    "250m_16_days_NDVI",
    "250m_16_days_EVI",
    "250m_16_days_NIR_reflectance",
    "250m_16_days_MIR_reflectance",
    "250m_16_days_pixel_reliability",
)
_STATS_ASSETS: Tuple[str, ...] = (
    "250m_16_days_NDVI",
    "250m_16_days_EVI",
)

_POINT_COLUMNS: Tuple[str, ...] = (
    "date",
    "start_date",
    "end_date",
    "latitude",
    "longitude",
    "ndvi",
    "evi",
    "ndbi",
    "pixel_reliability",
    "satellite",
    "tile",
    "item_id",
)
_ZONAL_COLUMNS: Tuple[str, ...] = (
    "date",
    "start_date",
    "end_date",
    "ndvi_mean",
    "ndvi_median",
    "ndvi_std",
    "ndvi_min",
    "ndvi_max",
    "evi_mean",
    "evi_median",
    "evi_std",
    "pixel_count",
    "satellite",
)

DateLike = Union[str, dt.date, dt.datetime]


def _parse_iso_date(value: DateLike, name: str) -> str:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a YYYY-MM-DD string or date object")
    try:
        parsed = dt.date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{name} '{value}' must be in YYYY-MM-DD format") from exc
    return parsed.isoformat()


def _validate_common(
    start_date: DateLike,
    end_date: DateLike,
    satellite: str,
    timeout: int,
) -> Tuple[str, str, str]:
    start_iso = _parse_iso_date(start_date, "start_date")
    end_iso = _parse_iso_date(end_date, "end_date")
    if start_iso > end_iso:
        raise ValueError("start_date must be <= end_date")
    if not isinstance(satellite, str) or satellite.lower() not in _VALID_SATELLITES:
        raise ValueError(
            f"satellite must be one of {_VALID_SATELLITES}, got {satellite!r}"
        )
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    return start_iso, end_iso, satellite.lower()


def _read_geojson_geometry(
    geojson_file: Union[str, os.PathLike[str]],
) -> Dict[str, Any]:
    gdf = read_region(geojson_file)
    if gdf.empty:
        raise ValueError(f"GeoJSON file contains no geometries: {geojson_file}")
    union_geom = gdf.union_all() if hasattr(gdf, "union_all") else gdf.unary_union
    return dict(shapely_mapping(union_geom))


def _item_satellite(item_id: str) -> Optional[str]:
    if item_id.startswith("MOD13Q1."):
        return "terra"
    if item_id.startswith("MYD13Q1."):
        return "aqua"
    return None


def _item_tile(item_id: str, props: Dict[str, Any]) -> str:
    h = props.get("modis:horizontal-tile")
    v = props.get("modis:vertical-tile")
    if h is not None and v is not None:
        return f"h{int(h):02d}v{int(v):02d}"
    match = _TILE_RE.search(item_id)
    return match.group(1) if match else ""


def _parse_stac_item(item: Dict[str, Any], satellite: str) -> Optional[Dict[str, str]]:
    item_id = str(item.get("id", ""))
    sat = _item_satellite(item_id)
    if sat is None:
        return None
    if satellite != "both" and sat != satellite:
        return None
    props = item.get("properties") or {}
    raw_start = props.get("start_datetime") or props.get("datetime") or ""
    raw_end = props.get("end_datetime") or raw_start
    start_str = str(raw_start)[:10]
    end_str = str(raw_end)[:10]
    if not start_str or not end_str:
        return None
    return {
        "item_id": item_id,
        "satellite": sat,
        "start_date": start_str,
        "end_date": end_str,
        "tile": _item_tile(item_id, props),
    }


def _stac_search(
    intersects: Dict[str, Any],
    start_date: str,
    end_date: str,
    satellite: str,
    timeout: int,
) -> List[Dict[str, str]]:
    payload: Dict[str, Any] = {
        "collections": [MODIS_COLLECTION],
        "intersects": intersects,
        "datetime": f"{start_date}T00:00:00Z/{end_date}T23:59:59Z",
        "limit": 500,
    }
    headers = {"User-Agent": _UA}
    resp = _SESSION.post(
        STAC_SEARCH_URL, json=payload, headers=headers, timeout=timeout
    )
    resp.raise_for_status()
    page: Dict[str, Any] = resp.json()

    items: List[Dict[str, str]] = []
    seen_pages = set()
    current_body = payload

    for _ in range(100):
        for feat in page.get("features") or []:
            parsed = _parse_stac_item(feat, satellite)
            if parsed is not None:
                items.append(parsed)

        next_link = next(
            (
                link
                for link in (page.get("links") or [])
                if link.get("rel") == "next" and link.get("href")
            ),
            None,
        )
        if next_link is None:
            break

        href = str(next_link["href"])
        method = str(
            next_link.get("method") or ("POST" if "body" in next_link else "GET")
        ).upper()
        next_body: Optional[Dict[str, Any]] = None
        if method == "POST":
            next_body = next_link.get("body") or {}
            if next_link.get("merge"):
                next_body = {**current_body, **next_body}
            current_body = next_body
        page_sig = (href, json.dumps(next_body, sort_keys=True))
        if page_sig in seen_pages:
            break
        seen_pages.add(page_sig)
        if next_body is None:
            resp = _SESSION.get(href, headers=headers, timeout=timeout)
        else:
            resp = _SESSION.post(href, json=next_body, headers=headers, timeout=timeout)
        resp.raise_for_status()
        page = resp.json()

    return items


def _fetch_items(
    items: List[Dict[str, str]],
    url: str,
    assets: Sequence[str],
    timeout: int,
    body: Optional[Dict[str, Any]] = None,
) -> List[Tuple[Dict[str, str], Dict[str, Any]]]:
    """Query the Data API for each item, _WORKERS at a time.

    The result keeps the order of items and leaves out those that give a 404.
    """
    headers = {"User-Agent": _UA}

    def fetch(meta: Dict[str, str]) -> Optional[Dict[str, Any]]:
        params = [("collection", MODIS_COLLECTION), ("item", meta["item_id"])]
        params += [("assets", a) for a in assets]
        if body is None:
            resp = _SESSION.get(url, params=params, headers=headers, timeout=timeout)
        else:
            resp = _SESSION.post(
                url, params=params, json=body, headers=headers, timeout=timeout
            )
        if resp.status_code == 404:
            logger.debug("Skipping item %s (404 from %s)", meta["item_id"], url)
            return None
        resp.raise_for_status()
        return cast(Dict[str, Any], resp.json())

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        payloads = list(pool.map(fetch, items))
    return [(m, p) for m, p in zip(items, payloads) if p is not None]


def _to_float(value: Any) -> float:
    if value is None:
        return float("nan")
    try:
        out = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return out if math.isfinite(out) else float("nan")


def _scale_vi(raw: Any) -> float:
    val = _to_float(raw)
    if math.isnan(val) or val < _VI_MIN_RAW or val > _VI_MAX_RAW:
        return float("nan")
    return val * _SCALE_FACTOR


def _scale_reflectance(raw: Any) -> float:
    val = _to_float(raw)
    if math.isnan(val) or val <= 0.0 or val > _REFL_MAX_RAW:
        return float("nan")
    return val * _SCALE_FACTOR


def _parse_reliability(raw: Any) -> Optional[int]:
    val = _to_float(raw)
    if math.isnan(val):
        return None
    ival = int(round(val))
    if ival < 0:
        return None
    return ival


def _extract_point_bands(payload: Dict[str, Any]) -> Dict[str, Any]:
    values = payload.get("values") or []
    band_names = payload.get("band_names")
    mapped: Dict[str, Any] = {}
    if isinstance(band_names, list) and len(band_names) == len(values):
        for name, val in zip(band_names, values):
            clean = str(name)
            if clean.endswith("_b1"):
                clean = clean[:-3]
            mapped[clean] = val
    else:
        for asset, val in zip(_POINT_ASSETS, values):
            mapped[asset] = val
    return mapped


def _format_point_df(rows: List[Dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=list(_POINT_COLUMNS))
    for col in ("date", "start_date", "end_date"):
        df[col] = pd.to_datetime(df[col], format="%Y-%m-%d")
    for col in ("latitude", "longitude", "ndvi", "evi", "ndbi"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["pixel_reliability"] = pd.array(df["pixel_reliability"].tolist(), dtype="Int64")
    df = df.sort_values(
        ["date", "start_date", "satellite", "tile", "item_id"], kind="mergesort"
    ).reset_index(drop=True)
    return df


def _format_zonal_df(rows: List[Dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=list(_ZONAL_COLUMNS))
    for col in ("date", "start_date", "end_date"):
        df[col] = pd.to_datetime(df[col], format="%Y-%m-%d")
    for col in (
        "ndvi_mean",
        "ndvi_median",
        "ndvi_std",
        "ndvi_min",
        "ndvi_max",
        "evi_mean",
        "evi_median",
        "evi_std",
    ):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["pixel_count"] = df["pixel_count"].astype("int64")
    df = df.sort_values(["date", "start_date", "satellite"], kind="mergesort")
    return df.reset_index(drop=True)


def _load_modis_cache(key: str, kind: str) -> Optional[pd.DataFrame]:
    cached = _cache.load_cached_frame(key)
    if cached is None:
        return None
    # restores Python's dtypes on entries R wrote
    rows = cast(List[Dict[str, Any]], cached.to_dict(orient="records"))
    return _format_point_df(rows) if kind == "point" else _format_zonal_df(rows)


def _find_band_stats(
    statistics: Dict[str, Any], asset: str
) -> Optional[Dict[str, Any]]:
    for candidate in (f"{asset}_b1", asset):
        val = statistics.get(candidate)
        if isinstance(val, dict):
            return val
    for key, val in statistics.items():
        if key.startswith(asset) and isinstance(val, dict):
            return val
    return None


def _combine_band_stats(
    band_stats: Sequence[Dict[str, Any]],
) -> Tuple[float, float, float, float, float, int]:
    """Combine per-tile statistics using pixel-count weights and pooled std."""
    valid: List[Tuple[int, Dict[str, Any]]] = []
    for entry in band_stats:
        cnt = _to_float(entry.get("count"))
        mean_raw = _to_float(entry.get("mean"))
        if not math.isnan(cnt) and cnt > 0 and not math.isnan(mean_raw):
            valid.append((int(round(cnt)), entry))

    if not valid:
        nan = float("nan")
        return nan, nan, nan, nan, nan, 0

    def scaled(stat: str) -> List[Tuple[int, float]]:
        vals = [(cnt, _to_float(e.get(stat)) * _SCALE_FACTOR) for cnt, e in valid]
        return [(cnt, v) for cnt, v in vals if not math.isnan(v)]

    def weighted(pairs: List[Tuple[int, float]]) -> float:
        if not pairs:
            return float("nan")
        return sum(cnt * v for cnt, v in pairs) / sum(cnt for cnt, _ in pairs)

    with_std = [
        (
            cnt,
            _to_float(e.get("mean")) * _SCALE_FACTOR,
            _to_float(e.get("std")) * _SCALE_FACTOR,
        )
        for cnt, e in valid
    ]
    with_std = [row for row in with_std if not math.isnan(row[2])]
    std_mu = weighted([(cnt, m) for cnt, m, _ in with_std])
    pooled_var = weighted(
        [(cnt, sd * sd + (m - std_mu) ** 2) for cnt, m, sd in with_std]
    )
    return (
        weighted(scaled("mean")),
        weighted(scaled("median")),
        math.sqrt(pooled_var),
        min((v for _, v in scaled("min")), default=float("nan")),
        max((v for _, v in scaled("max")), default=float("nan")),
        sum(cnt for cnt, _ in valid),
    )


def _fetch_zonal_stats(
    geometry: Dict[str, Any],
    start_date: str,
    end_date: str,
    satellite: str,
    timeout: int,
) -> pd.DataFrame:
    items = _stac_search(geometry, start_date, end_date, satellite, timeout)
    if not items:
        return _format_zonal_df([])

    feature: Dict[str, Any] = {
        "type": "Feature",
        "geometry": geometry,
        "properties": {},
    }
    stats_url = f"{DATA_API_BASE}/item/statistics"

    grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for meta, payload in _fetch_items(
        items, stats_url, _STATS_ASSETS, timeout, body=feature
    ):
        statistics = (payload.get("properties") or {}).get("statistics") or {}
        ndvi_stat = _find_band_stats(statistics, "250m_16_days_NDVI")
        evi_stat = _find_band_stats(statistics, "250m_16_days_EVI")

        group_key = (meta["start_date"], meta["satellite"])
        bucket = grouped.setdefault(
            group_key,
            {
                "start_date": meta["start_date"],
                "end_date": meta["end_date"],
                "satellite": meta["satellite"],
                "ndvi": [],
                "evi": [],
            },
        )
        if meta["end_date"] > bucket["end_date"]:
            bucket["end_date"] = meta["end_date"]
        if ndvi_stat is not None:
            bucket["ndvi"].append(ndvi_stat)
        if evi_stat is not None:
            bucket["evi"].append(evi_stat)

    rows: List[Dict[str, Any]] = []
    for bucket in grouped.values():
        ndvi_mean, ndvi_med, ndvi_std, ndvi_min, ndvi_max, ndvi_cnt = (
            _combine_band_stats(bucket["ndvi"])
        )
        evi_mean, evi_med, evi_std, _, _, evi_cnt = _combine_band_stats(bucket["evi"])
        rows.append(
            {
                "date": bucket["end_date"],
                "start_date": bucket["start_date"],
                "end_date": bucket["end_date"],
                "ndvi_mean": ndvi_mean,
                "ndvi_median": ndvi_med,
                "ndvi_std": ndvi_std,
                "ndvi_min": ndvi_min,
                "ndvi_max": ndvi_max,
                "evi_mean": evi_mean,
                "evi_median": evi_med,
                "evi_std": evi_std,
                "pixel_count": ndvi_cnt if ndvi_cnt > 0 else evi_cnt,
                "satellite": bucket["satellite"],
            }
        )

    return _format_zonal_df(rows)


def modis_ndvi_point(
    latitude: float,
    longitude: float,
    start_date: DateLike,
    end_date: DateLike,
    satellite: str = "terra",
    use_cache: bool = True,
    timeout: int = 30,
) -> pd.DataFrame:
    """Fetch MODIS 250m 16-day NDVI, EVI, and NDBI for a single point.

    Queries the Microsoft Planetary Computer STAC and Data API for MODIS
    Collection 6.1 ``MOD13Q1`` (Terra) and/or ``MYD13Q1`` (Aqua) 16-day
    composites (8-day combined cadence when ``satellite="both"``). No API key
    is required.

    Args:
        latitude: Point latitude in decimal degrees (``-90`` to ``90``).
        longitude: Point longitude in decimal degrees (``-180`` to ``180``).
        start_date: Start date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        end_date: End date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        satellite: ``"terra"`` (MOD13Q1), ``"aqua"`` (MYD13Q1), or ``"both"``.
        use_cache: If ``True``, read from and save to the local disk cache.
        timeout: HTTP request timeout in seconds.

    Returns:
        DataFrame with columns ``date``, ``start_date``, ``end_date``,
        ``latitude``, ``longitude``, ``ndvi``, ``evi``, ``ndbi``,
        ``pixel_reliability``, ``satellite``, ``tile``, and ``item_id``.
        ``date`` equals ``end_date`` of each 16-day composite.
    """
    start_iso, end_iso, sat = _validate_common(start_date, end_date, satellite, timeout)
    lat, lon = validate_point(latitude, longitude)

    cache_params: Dict[str, Any] = {
        "source": "modis",
        "query": "point",
        "latitude": lat,
        "longitude": lon,
        "start_date": start_iso,
        "end_date": end_iso,
        "satellite": sat,
    }
    ckey = _cache.source_cache_key(cache_params)
    if use_cache:
        cached = _load_modis_cache(ckey, "point")
        if cached is not None:
            return cached

    geom: Dict[str, Any] = {"type": "Point", "coordinates": [lon, lat]}
    items = _stac_search(geom, start_iso, end_iso, sat, timeout)

    point_url = f"{DATA_API_BASE}/item/point/{lon},{lat}"
    rows: List[Dict[str, Any]] = []
    for meta, payload in _fetch_items(items, point_url, _POINT_ASSETS, timeout):
        bands = _extract_point_bands(payload)

        ndvi_val = _scale_vi(bands.get("250m_16_days_NDVI"))
        evi_val = _scale_vi(bands.get("250m_16_days_EVI"))
        nir_val = _scale_reflectance(bands.get("250m_16_days_NIR_reflectance"))
        mir_val = _scale_reflectance(bands.get("250m_16_days_MIR_reflectance"))
        ndbi_val = _calc_ndbi(mir_val, nir_val)
        reliability = _parse_reliability(bands.get("250m_16_days_pixel_reliability"))

        rows.append(
            {
                "date": meta["end_date"],
                "start_date": meta["start_date"],
                "end_date": meta["end_date"],
                "latitude": lat,
                "longitude": lon,
                "ndvi": ndvi_val,
                "evi": evi_val,
                "ndbi": ndbi_val,
                "pixel_reliability": reliability,
                "satellite": meta["satellite"],
                "tile": meta["tile"],
                "item_id": meta["item_id"],
            }
        )

    df = _format_point_df(rows)
    if use_cache:
        _cache.save_cached_frame(ckey, df)
    return df


def modis_ndvi_bbox(
    north: float,
    south: float,
    east: float,
    west: float,
    start_date: DateLike,
    end_date: DateLike,
    satellite: str = "terra",
    use_cache: bool = True,
    timeout: int = 30,
) -> pd.DataFrame:
    """Fetch MODIS 250m 16-day zonal NDVI and EVI statistics for a bounding box.

    Queries the Microsoft Planetary Computer STAC and Data API for MODIS
    Collection 6.1 ``MOD13Q1`` (Terra) and/or ``MYD13Q1`` (Aqua). When multiple
    MODIS tiles intersect the bounding box on the same composite date, results
    are aggregated using pixel-count-weighted averages and pooled standard
    deviation.

    Args:
        north: Northern latitude bound (``-90`` to ``90``).
        south: Southern latitude bound (``-90`` to ``90``).
        east: Eastern longitude bound (``-180`` to ``180``).
        west: Western longitude bound (``-180`` to ``180``).
        start_date: Start date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        end_date: End date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        satellite: ``"terra"`` (MOD13Q1), ``"aqua"`` (MYD13Q1), or ``"both"``.
        use_cache: If ``True``, read from and save to the local disk cache.
        timeout: HTTP request timeout in seconds.

    Returns:
        DataFrame with columns ``date``, ``start_date``, ``end_date``,
        ``ndvi_mean``, ``ndvi_median``, ``ndvi_std``, ``ndvi_min``,
        ``ndvi_max``, ``evi_mean``, ``evi_median``, ``evi_std``,
        ``pixel_count``, and ``satellite``.
    """
    start_iso, end_iso, sat = _validate_common(start_date, end_date, satellite, timeout)
    n, s, e, w = validate_bbox(north, south, east, west)

    cache_params: Dict[str, Any] = {
        "source": "modis",
        "query": "bbox",
        "north": n,
        "south": s,
        "east": e,
        "west": w,
        "start_date": start_iso,
        "end_date": end_iso,
        "satellite": sat,
    }
    ckey = _cache.source_cache_key(cache_params)
    if use_cache:
        cached = _load_modis_cache(ckey, "zonal")
        if cached is not None:
            return cached

    geom = create_geojson_from_bbox(w, s, e, n)["geometry"]
    df = _fetch_zonal_stats(geom, start_iso, end_iso, sat, timeout)
    if use_cache:
        _cache.save_cached_frame(ckey, df)
    return df


def modis_ndvi_geojson(
    geojson_file: Union[str, os.PathLike[str]],
    start_date: DateLike,
    end_date: DateLike,
    satellite: str = "terra",
    use_cache: bool = True,
    timeout: int = 30,
) -> pd.DataFrame:
    """Fetch MODIS 250m 16-day zonal NDVI and EVI statistics for a GeoJSON region.

    Reads the GeoJSON file, dissolves multiple features into a single union
    geometry in WGS84 (EPSG:4326), and queries the Microsoft Planetary Computer
    STAC and Data API for MODIS Collection 6.1 ``MOD13Q1`` (Terra) and/or
    ``MYD13Q1`` (Aqua).

    Args:
        geojson_file: Path to a GeoJSON polygon/multipolygon file.
        start_date: Start date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        end_date: End date (``"YYYY-MM-DD"`` or :class:`datetime.date`).
        satellite: ``"terra"`` (MOD13Q1), ``"aqua"`` (MYD13Q1), or ``"both"``.
        use_cache: If ``True``, read from and save to the local disk cache.
        timeout: HTTP request timeout in seconds.

    Returns:
        DataFrame with columns ``date``, ``start_date``, ``end_date``,
        ``ndvi_mean``, ``ndvi_median``, ``ndvi_std``, ``ndvi_min``,
        ``ndvi_max``, ``evi_mean``, ``evi_median``, ``evi_std``,
        ``pixel_count``, and ``satellite``.
    """
    start_iso, end_iso, sat = _validate_common(start_date, end_date, satellite, timeout)
    geom = _read_geojson_geometry(geojson_file)

    cache_params: Dict[str, Any] = {
        "source": "modis",
        "query": "geojson",
        "geometry_type": geom["type"],
        "coordinates": geom["coordinates"],
        "start_date": start_iso,
        "end_date": end_iso,
        "satellite": sat,
    }
    ckey = _cache.source_cache_key(cache_params)
    if use_cache:
        cached = _load_modis_cache(ckey, "zonal")
        if cached is not None:
            return cached

    df = _fetch_zonal_stats(geom, start_iso, end_iso, sat, timeout)
    if use_cache:
        _cache.save_cached_frame(ckey, df)
    return df
