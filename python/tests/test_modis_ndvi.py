"""Offline unit tests for MODIS 250m NDVI/EVI/NDBI fetcher."""

import datetime as dt
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

import varunayan
from varunayan.modis_ndvi import (
    _POINT_ASSETS,
    _POINT_COLUMNS,
    _ZONAL_COLUMNS,
    _fetch_items,
    modis_ndvi_bbox,
    modis_ndvi_geojson,
    modis_ndvi_point,
)


def _mock_response(payload: Any, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = RuntimeError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def _stac_item(
    item_id: str,
    start_date: str,
    end_date: str,
    h: int = 25,
    v: int = 7,
) -> Dict[str, Any]:
    return {
        "id": item_id,
        "properties": {
            "start_datetime": f"{start_date}T00:00:00.000000Z",
            "end_datetime": f"{end_date}T23:59:59.000000Z",
            "modis:horizontal-tile": h,
            "modis:vertical-tile": v,
        },
    }


def _point_payload(values: List[Any]) -> Dict[str, Any]:
    return {
        "coordinates": [77.5946, 12.9716],
        "values": values,
        "band_names": [f"{a}_b1" for a in _POINT_ASSETS],
    }


def _stats_payload(
    ndvi_stats: Dict[str, Any], evi_stats: Dict[str, Any]
) -> Dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {
            "statistics": {
                "250m_16_days_NDVI_b1": ndvi_stats,
                "250m_16_days_EVI_b1": evi_stats,
            }
        },
    }


def test_modis_exported_in_all() -> None:
    for name in ("modis_ndvi_point", "modis_ndvi_bbox", "modis_ndvi_geojson"):
        assert name in varunayan.__all__
        assert hasattr(varunayan, name)


@patch("varunayan.modis_ndvi._SESSION.get")
@patch("varunayan.modis_ndvi._SESSION.post")
def test_modis_ndvi_point_terra_aqua_both_and_ndbi(
    mock_post: MagicMock, mock_get: MagicMock, tmp_path: Path
) -> None:
    stac_resp = _mock_response(
        {
            "features": [
                _stac_item(
                    "MOD13Q1.A2024177.h25v07.061.2024195021538",
                    "2024-06-25",
                    "2024-07-10",
                ),
                _stac_item(
                    "MYD13Q1.A2024169.h25v07.061.2024186003354",
                    "2024-06-17",
                    "2024-07-02",
                ),
                _stac_item(
                    "MOD13Q1.A2024161.h25v07.061.2024178000001",
                    "2024-06-09",
                    "2024-06-24",
                ),
            ],
            "links": [],
        }
    )
    mock_post.return_value = stac_resp

    def fake_get(url: str, params: Any = None, **kwargs: Any) -> MagicMock:
        item_id = dict(params)["item"]
        if item_id.startswith("MOD13Q1.A2024177"):
            return _mock_response(_point_payload([5255.0, 2758.0, 2392.0, 829.0, 1.0]))
        if item_id.startswith("MYD13Q1."):
            return _mock_response(_point_payload([4800.0, 2500.0, 2000.0, 1200.0, 0.0]))
        return _mock_response(_point_payload([6000.0, 3200.0, 2500.0, 1000.0, 0.0]))

    mock_get.side_effect = fake_get

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        terra = modis_ndvi_point(
            12.9716, 77.5946, "2024-06-01", "2024-07-01", satellite="terra"
        )
        aqua = modis_ndvi_point(
            12.9716, 77.5946, dt.date(2024, 6, 1), dt.date(2024, 7, 1), satellite="aqua"
        )
        both = modis_ndvi_point(
            12.9716, 77.5946, "2024-06-01", "2024-07-01", satellite="both"
        )

    assert list(terra.columns) == list(_POINT_COLUMNS)
    assert len(terra) == 2
    assert terra["satellite"].tolist() == ["terra", "terra"]
    # causal: stamped at composite end
    assert terra["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-06-24",
        "2024-07-10",
    ]
    assert (terra["date"] == terra["end_date"]).all()
    assert terra["ndvi"].iloc[1] == pytest.approx(0.5255)
    assert terra["evi"].iloc[1] == pytest.approx(0.2758)
    assert terra["ndbi"].iloc[1] == pytest.approx((0.0829 - 0.2392) / (0.0829 + 0.2392))
    assert terra["pixel_reliability"].iloc[1] == 1
    assert terra["tile"].iloc[1] == "h25v07"

    assert len(aqua) == 1
    assert aqua["satellite"].tolist() == ["aqua"]
    assert aqua["ndvi"].iloc[0] == pytest.approx(0.48)
    assert aqua["ndbi"].iloc[0] == pytest.approx((0.12 - 0.20) / (0.12 + 0.20))

    assert len(both) == 3
    assert both["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-06-24",
        "2024-07-02",
        "2024-07-10",
    ]


@patch("varunayan.modis_ndvi._WORKERS", 1)
@patch("varunayan.modis_ndvi._SESSION.get")
@patch("varunayan.modis_ndvi._SESSION.post")
def test_modis_ndvi_point_fill_values_and_404(
    mock_post: MagicMock, mock_get: MagicMock, tmp_path: Path
) -> None:
    mock_post.return_value = _mock_response(
        {
            "features": [
                _stac_item("MOD13Q1.A2024161.h25v07.061.1", "2024-06-09", "2024-06-24"),
                _stac_item("MOD13Q1.A2024177.h25v07.061.2", "2024-06-25", "2024-07-10"),
                _stac_item("MOD13Q1.A2024193.h25v07.061.3", "2024-07-11", "2024-07-26"),
            ],
            "links": [],
        }
    )
    mock_get.side_effect = [
        # fill values and out-of-range
        _mock_response(_point_payload([-3000.0, 12000.0, 0.0, -1000.0, -1.0])),
        # zero MIR gives NaN NDBI
        _mock_response(_point_payload([-2500.0, 4000.0, 2000.0, 0.0, 3.0])),
        # out-of-bounds tile 404s and is skipped
        _mock_response({}, status_code=404),
    ]

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        df = modis_ndvi_point(
            12.9716, 77.5946, "2024-06-01", "2024-07-31", use_cache=False
        )

    assert len(df) == 2
    assert math.isnan(df["ndvi"].iloc[0])
    assert math.isnan(df["evi"].iloc[0])
    assert math.isnan(df["ndbi"].iloc[0])
    assert pd.isna(df["pixel_reliability"].iloc[0])

    assert math.isnan(df["ndvi"].iloc[1])  # -2500 < -2000
    assert df["evi"].iloc[1] == pytest.approx(0.4)
    assert math.isnan(df["ndbi"].iloc[1])  # mir == 0
    assert df["pixel_reliability"].iloc[1] == 3


@patch("varunayan.modis_ndvi._SESSION.get")
@patch("varunayan.modis_ndvi._SESSION.post")
def test_stac_pagination_post_and_get(
    mock_post: MagicMock, mock_get: MagicMock, tmp_path: Path
) -> None:
    page1 = _mock_response(
        {
            "features": [
                _stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10")
            ],
            "links": [
                {
                    "rel": "next",
                    "method": "POST",
                    "href": "https://planetarycomputer.microsoft.com/api/stac/v1/search",
                    "body": {"collections": ["modis-13Q1-061"], "token": "next:p2"},
                }
            ],
        }
    )
    page2 = _mock_response(
        {
            "features": [
                _stac_item("MOD13Q1.A2024161.h25v07.061.2", "2024-06-09", "2024-06-24")
            ],
            "links": [
                {
                    "rel": "next",
                    "method": "GET",
                    "href": "https://planetarycomputer.microsoft.com/api/stac/v1/search?page=3",
                }
            ],
        }
    )
    page3 = _mock_response(
        {
            "features": [
                _stac_item("MOD13Q1.A2024145.h25v07.061.3", "2024-05-24", "2024-06-08")
            ],
            "links": [],
        }
    )
    mock_post.side_effect = [page1, page2]

    def fake_get(url: str, params: Any = None, **kwargs: Any) -> MagicMock:
        if "stac/v1/search?page=3" in url:
            return page3
        return _mock_response(_point_payload([5000.0, 2500.0, 2000.0, 1000.0, 0.0]))

    mock_get.side_effect = fake_get

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        df = modis_ndvi_point(
            12.9716, 77.5946, "2024-05-20", "2024-07-15", use_cache=False
        )

    assert len(df) == 3
    assert df["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-06-08",
        "2024-06-24",
        "2024-07-10",
    ]


@patch("varunayan.modis_ndvi._SESSION.get")
@patch("varunayan.modis_ndvi._SESSION.post")
def test_modis_ndvi_point_caching_and_corrupt_recovery(
    mock_post: MagicMock, mock_get: MagicMock, tmp_path: Path
) -> None:
    mock_post.return_value = _mock_response(
        {
            "features": [
                _stac_item("MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10")
            ],
            "links": [],
        }
    )
    mock_get.return_value = _mock_response(
        _point_payload([5255.0, 2758.0, 2392.0, 829.0, 1.0])
    )

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        first = modis_ndvi_point(
            12.9716, 77.5946, "2024-06-01", "2024-07-01", use_cache=True
        )
        assert mock_post.call_count == 1
        assert mock_get.call_count == 1

        second = modis_ndvi_point(
            12.9716, 77.5946, "2024-06-01", "2024-07-01", use_cache=True
        )
        assert mock_post.call_count == 1
        assert mock_get.call_count == 1
        pd.testing.assert_frame_equal(first, second)

        cache_files = list((tmp_path / "modis").glob("modis_*.json.gz"))
        assert len(cache_files) == 1
        cache_files[0].write_text("{broken json")
        with pytest.warns(UserWarning, match="unreadable cache file"):
            third = modis_ndvi_point(
                12.9716, 77.5946, "2024-06-01", "2024-07-01", use_cache=True
            )
        assert mock_post.call_count == 2
        pd.testing.assert_frame_equal(first, third)


@patch("varunayan.modis_ndvi._WORKERS", 1)
@patch("varunayan.modis_ndvi._SESSION.post")
def test_modis_ndvi_bbox_multi_tile_weighted_aggregation(
    mock_post: MagicMock, tmp_path: Path
) -> None:
    stac_resp = _mock_response(
        {
            "features": [
                _stac_item(
                    "MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10", 25, 7
                ),
                _stac_item(
                    "MOD13Q1.A2024177.h25v06.061.2", "2024-06-25", "2024-07-10", 25, 6
                ),
                _stac_item(
                    "MYD13Q1.A2024169.h25v07.061.3", "2024-06-17", "2024-07-02", 25, 7
                ),
            ],
            "links": [],
        }
    )
    tile1_stats = _mock_response(
        _stats_payload(
            {
                "mean": 4000.0,
                "median": 3900.0,
                "std": 1000.0,
                "min": 500.0,
                "max": 8500.0,
                "count": 100,
            },
            {
                "mean": 2000.0,
                "median": 1900.0,
                "std": 600.0,
                "min": 400.0,
                "max": 5000.0,
                "count": 100,
            },
        )
    )
    tile2_stats = _mock_response(
        _stats_payload(
            {
                "mean": 6000.0,
                "median": 6100.0,
                "std": 2000.0,
                "min": 900.0,
                "max": 9500.0,
                "count": 300,
            },
            {
                "mean": 3200.0,
                "median": 3100.0,
                "std": 1000.0,
                "min": 600.0,
                "max": 7500.0,
                "count": 300,
            },
        )
    )
    aqua_stats = _mock_response(
        _stats_payload(
            {
                "mean": 5000.0,
                "median": 5000.0,
                "std": 1200.0,
                "min": 1000.0,
                "max": 8000.0,
                "count": 200,
            },
            {
                "mean": 2500.0,
                "median": 2500.0,
                "std": 700.0,
                "min": 500.0,
                "max": 5500.0,
                "count": 200,
            },
        )
    )
    mock_post.side_effect = [stac_resp, tile1_stats, tile2_stats, aqua_stats]

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        df = modis_ndvi_bbox(
            20.1, 19.9, 77.6, 77.5, "2024-06-15", "2024-07-10", satellite="both"
        )
        df_cached = modis_ndvi_bbox(
            20.1, 19.9, 77.6, 77.5, "2024-06-15", "2024-07-10", satellite="both"
        )

    assert mock_post.call_count == 4
    pd.testing.assert_frame_equal(df, df_cached)
    assert list(df.columns) == list(_ZONAL_COLUMNS)
    assert len(df) == 2
    assert df["satellite"].tolist() == ["aqua", "terra"]

    terra = df.iloc[1]
    assert terra["date"].strftime("%Y-%m-%d") == "2024-07-10"
    assert terra["pixel_count"] == 400
    exp_mean = (100 * 0.4 + 300 * 0.6) / 400
    exp_med = (100 * 0.39 + 300 * 0.61) / 400
    exp_std = math.sqrt(
        (
            100 * (0.1**2 + (0.4 - exp_mean) ** 2)
            + 300 * (0.2**2 + (0.6 - exp_mean) ** 2)
        )
        / 400
    )
    assert terra["ndvi_mean"] == pytest.approx(exp_mean)
    assert terra["ndvi_median"] == pytest.approx(exp_med)
    assert terra["ndvi_std"] == pytest.approx(exp_std)
    assert terra["ndvi_min"] == pytest.approx(0.05)
    assert terra["ndvi_max"] == pytest.approx(0.95)
    assert terra["evi_mean"] == pytest.approx((100 * 0.2 + 300 * 0.32) / 400)


@patch("varunayan.modis_ndvi._SESSION.post")
def test_modis_ndvi_geojson_union_and_caching(
    mock_post: MagicMock, tmp_path: Path
) -> None:
    geojson_path = tmp_path / "two_polys.geojson"
    geojson_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"id": 1},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [77.5, 12.9],
                                    [77.6, 12.9],
                                    [77.6, 13.0],
                                    [77.5, 13.0],
                                    [77.5, 12.9],
                                ]
                            ],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {"id": 2},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [77.6, 12.9],
                                    [77.7, 12.9],
                                    [77.7, 13.0],
                                    [77.6, 13.0],
                                    [77.6, 12.9],
                                ]
                            ],
                        },
                    },
                ],
            }
        )
    )
    mock_post.side_effect = [
        _mock_response(
            {
                "features": [
                    _stac_item(
                        "MOD13Q1.A2024177.h25v07.061.1", "2024-06-25", "2024-07-10"
                    )
                ],
                "links": [],
            }
        ),
        _mock_response(
            _stats_payload(
                {
                    "mean": 3720.0,
                    "median": 3511.0,
                    "std": 1566.0,
                    "min": 441.0,
                    "max": 8987.0,
                    "count": 2378,
                },
                {
                    "mean": 2195.0,
                    "median": 1974.0,
                    "std": 1027.0,
                    "min": 455.0,
                    "max": 7486.0,
                    "count": 2378,
                },
            )
        ),
    ]

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        df = modis_ndvi_geojson(geojson_path, "2024-06-01", "2024-07-01")
        df2 = modis_ndvi_geojson(geojson_path, "2024-06-01", "2024-07-01")

    assert mock_post.call_count == 2
    stac_body = mock_post.call_args_list[0].kwargs["json"]
    stats_body = mock_post.call_args_list[1].kwargs["json"]
    assert stac_body["intersects"]["type"] in ("Polygon", "MultiPolygon")
    assert stats_body["type"] == "Feature"
    assert df["ndvi_mean"].iloc[0] == pytest.approx(0.372)
    assert df["pixel_count"].iloc[0] == 2378
    pd.testing.assert_frame_equal(df, df2)


@patch("varunayan.modis_ndvi._SESSION.post")
def test_empty_stac_response(mock_post: MagicMock, tmp_path: Path) -> None:
    mock_post.return_value = _mock_response({"features": [], "links": []})

    with patch("varunayan.cache.get_cache_dir", return_value=tmp_path):
        pt = modis_ndvi_point(12.97, 77.59, "2024-06-01", "2024-06-05", use_cache=False)
        bb = modis_ndvi_bbox(
            13.0, 12.9, 77.6, 77.5, "2024-06-01", "2024-06-05", use_cache=False
        )

    assert pt.empty
    assert list(pt.columns) == list(_POINT_COLUMNS)
    assert bb.empty
    assert list(bb.columns) == list(_ZONAL_COLUMNS)


def test_modis_invalid_arguments(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="satellite"):
        modis_ndvi_point(12.9, 77.5, "2024-06-01", "2024-07-01", satellite="landsat")
    with pytest.raises(ValueError, match="start_date"):
        modis_ndvi_point(12.9, 77.5, "2024-07-01", "2024-06-01")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        modis_ndvi_point(12.9, 77.5, "not-a-date", "2024-07-01")
    with pytest.raises(ValueError, match="latitude"):
        modis_ndvi_point(95.0, 77.5, "2024-06-01", "2024-07-01")
    with pytest.raises(ValueError, match="longitude"):
        modis_ndvi_point(12.9, 200.0, "2024-06-01", "2024-07-01")
    with pytest.raises(ValueError, match="timeout"):
        modis_ndvi_point(12.9, 77.5, "2024-06-01", "2024-07-01", timeout=0)
    with pytest.raises(ValueError, match="north"):
        modis_ndvi_bbox(12.0, 13.0, 77.6, 77.5, "2024-06-01", "2024-07-01")
    with pytest.raises(ValueError, match="east"):
        modis_ndvi_bbox(13.0, 12.0, 77.4, 77.5, "2024-06-01", "2024-07-01")
    with pytest.raises(FileNotFoundError, match="GeoJSON file not found"):
        modis_ndvi_geojson(tmp_path / "missing.geojson", "2024-06-01", "2024-07-01")


@patch("varunayan.modis_ndvi._SESSION.get")
def test_items_are_fetched_at_once_and_kept_in_order(mock_get: MagicMock) -> None:
    # a sequential loop would time out here
    barrier = threading.Barrier(4, timeout=10)

    def reply(url: str, params: list, **_: object) -> MagicMock:
        barrier.wait()
        item = dict(params)["item"]
        time.sleep(0.02 * (3 - int(item)))
        return _mock_response({"id": item}, status_code=404 if item == "2" else 200)

    mock_get.side_effect = reply
    got = _fetch_items([{"item_id": str(i)} for i in range(4)], "u", ["a"], 5)
    assert [(m["item_id"], p["id"]) for m, p in got] == [
        ("0", "0"),
        ("1", "1"),
        ("3", "3"),
    ]


@pytest.mark.parametrize("body", [None, {"type": "Feature"}])
def test_server_errors_are_retried(body: Any) -> None:
    statuses = [503, 200]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(statuses.pop(0))
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = do_GET

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    adapter = varunayan.modis_ndvi._SESSION.get_adapter("https://x")
    varunayan.modis_ndvi._SESSION.mount("http://127.0.0.1", adapter)
    try:
        url = f"http://127.0.0.1:{server.server_port}/item"
        items = [{"item_id": "a"}]
        assert _fetch_items(items, url, ["ndvi"], 5, body) == [(items[0], {})]
        assert statuses == []
    finally:
        varunayan.modis_ndvi._SESSION.adapters.pop("http://127.0.0.1")
        server.shutdown()
        server.server_close()
