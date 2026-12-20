"""Write varunayan tables to Parquet or GeoParquet."""

import importlib.util
from pathlib import Path
from typing import Optional, Sequence, Union

import geopandas as gpd
import pandas as pd

# filters usually pick a variable, then a time window, then a place
SORT_ORDER = (
    "variable",
    "model",
    "scenario",
    "experiment",
    "valid_time",
    "datetime",
    "date",
    "time",
    "year",
    "month",
    "day",
    "level",
    "pressure_level",
    "latitude",
    "longitude",
)


def export_parquet(
    df: pd.DataFrame,
    path: Union[str, Path],
    sort_by: Optional[Sequence[str]] = None,
    geometry: bool = False,
    row_group_size: int = 100_000,
) -> Path:
    """Write a table to Parquet, or GeoParquet, with rows sorted for fast reads.

    Sorted rows let readers skip the row groups that a filter excludes. R's
    ``export_parquet()`` writes the same files.

    Args:
        df: A DataFrame or GeoDataFrame.
        path: Output file.
        sort_by: Columns to sort by. Default: the columns of ``SORT_ORDER``
            that ``df`` has, in that order.
        geometry: Add point geometry from ``longitude`` and ``latitude`` and
            write GeoParquet. A GeoDataFrame is always written as GeoParquet,
            in longitude and latitude (EPSG:4326).
        row_group_size: Rows in each row group.

    Returns:
        The path written.

    Raises:
        ImportError: pyarrow is not installed.
        KeyError: A ``sort_by`` column, or ``longitude``/``latitude`` when
            ``geometry`` is True, is missing.
    """
    if importlib.util.find_spec("pyarrow") is None:
        raise ImportError(
            "export_parquet needs pyarrow: pip install 'varunayan[parquet]'"
        )

    if isinstance(sort_by, str):
        sort_by = [sort_by]
    keys = (
        list(sort_by)
        if sort_by is not None
        else [c for c in SORT_ORDER if c in df.columns]
    )
    out = (
        df.sort_values(keys, kind="mergesort", ignore_index=True)
        if keys
        else df.reset_index(drop=True)
    )
    if geometry and not isinstance(out, gpd.GeoDataFrame):
        points = gpd.points_from_xy(out["longitude"], out["latitude"])
        out = gpd.GeoDataFrame(out, geometry=points, crs="EPSG:4326")
    elif isinstance(out, gpd.GeoDataFrame) and out.crs and out.crs.to_epsg() != 4326:
        out = out.to_crs(4326)

    path = Path(path)
    out.to_parquet(path, index=False, row_group_size=row_group_size)
    return path
