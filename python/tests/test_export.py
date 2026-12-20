"""export_parquet: sorted rows, Parquet and GeoParquet."""

import geopandas as gpd
import pandas as pd
import pytest

from varunayan import export_parquet

pq = pytest.importorskip("pyarrow.parquet")


def _grid() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "longitude": [73.0, 72.0, 73.0, 72.0],
            "latitude": [19.0, 19.0, 18.0, 18.0],
            "date": pd.to_datetime(["2020-01-02", "2020-01-01"] * 2),
            "variable": ["t2m", "t2m", "tp", "t2m"],
            "value": [1.0, 2.0, 3.0, 4.0],
        }
    )


def test_rows_sorted_by_variable_time_place(tmp_path):
    path = export_parquet(_grid(), tmp_path / "g.parquet", row_group_size=2)
    back = pd.read_parquet(path)
    assert list(back["variable"]) == ["t2m", "t2m", "t2m", "tp"]
    assert list(back["value"]) == [4.0, 2.0, 1.0, 3.0]
    assert pq.ParquetFile(path).metadata.num_row_groups == 2


def test_sort_by_and_geoparquet(tmp_path):
    path = export_parquet(
        _grid(), tmp_path / "g.parquet", sort_by=["value"], geometry=True
    )
    assert b"geo" in pq.read_schema(path).metadata
    back = gpd.read_parquet(path)
    assert list(back["value"]) == [1.0, 2.0, 3.0, 4.0]
    assert back.crs.to_epsg() == 4326
    assert back.geometry.x.tolist() == [73.0, 72.0, 73.0, 72.0]
