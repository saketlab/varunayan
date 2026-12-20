"""Disk cache for downloaded climate data."""

import gzip
import hashlib
import json
import os
import sys
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from ._geo_utils import atomic_open

CACHE_SOURCES = (
    "era5",
    "imd",
    "cru_ts",
    "hadex3",
    "cmip6",
    "nexgddp",
    "modis",
    "open_meteo",
)


def get_cache_dir() -> Path:
    """
    Get the cache directory for varunayan.

    ``VARUNAYAN_CACHE_DIR`` sets it. The default is the directory R's
    ``tools::R_user_dir("varunayan", "cache")`` returns, so the Python and R
    packages share one cache:
    - Linux: ~/.cache/R/varunayan
    - macOS: ~/Library/Caches/org.R-project.R/R/varunayan
    - Windows: %LOCALAPPDATA%/R/cache/R/varunayan

    Returns:
        Path to the cache directory
    """
    override = os.environ.get("VARUNAYAN_CACHE_DIR")
    if override:
        cache_dir = Path(override)
    else:
        base = os.environ.get("R_USER_CACHE_DIR") or os.environ.get("XDG_CACHE_HOME")
        if not base:
            if os.name == "nt":
                base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "R", "cache")
            elif sys.platform == "darwin":
                base = str(Path.home() / "Library" / "Caches" / "org.R-project.R")
            else:
                base = str(Path.home() / ".cache")
        cache_dir = Path(base) / "R" / "varunayan"

    cache_dir.mkdir(parents=True, exist_ok=True)

    return cache_dir


def source_cache_dir(source: str) -> Path:
    """Return the cache subdirectory of one data source, creating it if needed."""
    if source not in CACHE_SOURCES:
        raise ValueError(f"source must be one of {CACHE_SOURCES}, got {source!r}")
    path = get_cache_dir() / source
    path.mkdir(parents=True, exist_ok=True)
    return path


def source_cache_key(fields: Dict[str, Any]) -> str:
    """Cache key for ``fields``; R's ``.source_cache_key`` gives the same key."""
    source = fields["source"]
    if source not in CACHE_SOURCES:
        raise ValueError(f"source must be one of {CACHE_SOURCES}, got {source!r}")

    def fmt(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, (list, tuple, np.ndarray)):
            return ",".join(fmt(x) for x in v)
        if isinstance(v, (bool, np.bool_)):
            return "true" if v else "false"
        if isinstance(v, (int, float, np.integer, np.floating)):
            return f"{float(v):.6f}"
        return str(v)

    text = ";".join(f"{k}={fmt(fields[k])}" for k in sorted(fields))
    digest = hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()
    return f"{source}_{digest}"


def _cached_frame_path(key: str) -> Path:
    source = next(s for s in CACHE_SOURCES if key.startswith(s + "_"))
    return source_cache_dir(source) / f"{key}.json.gz"


def _column_type(s: pd.Series) -> str:
    kind = s.dtype.kind
    if kind in "iu":
        return "integer"
    if kind == "f":
        return "double"
    if kind == "b":
        return "logical"
    if kind == "M":
        times = s.dropna()
        return "date" if (times == times.dt.normalize()).all() else "datetime"
    return "string"


def _column_values(kind: str, values: List[Any]) -> pd.Series:
    if kind in ("date", "datetime"):
        return pd.to_datetime(pd.Series(values, dtype=object))
    has_null = any(v is None for v in values)
    if kind == "integer":
        return pd.Series(values, dtype="Int64" if has_null else "int64")
    if kind == "double":
        return pd.Series(values, dtype="float64")
    if kind == "logical":
        return pd.Series(values, dtype="boolean" if has_null else "bool")
    # inferred, so text gets the dtype fresh frames have in this pandas version
    return pd.Series(values) if values else pd.Series(values, dtype=object)


def load_cached_frame(key: str) -> Optional[pd.DataFrame]:
    """Return the table cached under ``key`` by Python or R, or None."""
    path = _cached_frame_path(key)
    if not path.is_file():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            columns = json.load(fh)["columns"]
        return pd.DataFrame(
            {c["name"]: _column_values(c["type"], c["values"]) for c in columns}
        )
    except (OSError, EOFError, ValueError, KeyError, TypeError) as e:
        warnings.warn(f"Ignoring an unreadable cache file {path}: {e}")
        return None


def save_cached_frame(key: str, df: pd.DataFrame) -> Optional[Path]:
    """Cache ``df`` under ``key`` as typed columns in gzipped JSON, which R reads.

    A failed write warns and returns None; the data is still returned to callers.
    """
    columns = []
    for name, s in df.items():
        kind = _column_type(s)
        missing = s.isna()
        if kind == "double":
            missing |= ~np.isfinite(s.to_numpy(dtype=float, na_value=np.nan))
        if kind in ("date", "datetime"):
            s = s.dt.strftime("%Y-%m-%d" if kind == "date" else "%Y-%m-%dT%H:%M:%S")
        values = [None if m else v for v, m in zip(s.astype(object), missing)]
        columns.append({"name": str(name), "type": kind, "values": values})
    path = _cached_frame_path(key)
    try:
        with (
            atomic_open(path) as raw,
            gzip.open(raw, "wt", encoding="utf-8", compresslevel=6) as fh,
        ):
            fh.write(json.dumps({"columns": columns}, allow_nan=False))
    except OSError as e:
        warnings.warn(f"Could not cache {key}: {e}")
        return None
    return path


def _source_files(source: str = "all") -> List["tuple[str, Path]"]:
    """(source, path) for every finished file in the per-source cache dirs."""
    root = get_cache_dir()
    out = []
    for src in CACHE_SOURCES:
        if source not in ("all", src) or not (root / src).is_dir():
            continue
        out += [
            (src, f)
            for f in sorted((root / src).rglob("*"))
            if f.is_file() and not f.name.endswith((".part", ".tmp"))
        ]
    return out


def _generate_cache_key(params: Dict[str, Any]) -> str:
    """Generate MD5 hash from request parameters."""
    params_str = json.dumps(params, sort_keys=True, default=str)
    return hashlib.md5(params_str.encode(), usedforsecurity=False).hexdigest()


def _get_cache_metadata_path() -> Path:
    """Get path to cache metadata file."""
    return get_cache_dir() / "cache_metadata.json"


def _load_cache_metadata() -> Dict[str, Any]:
    """Load cache metadata from file."""
    metadata_path = _get_cache_metadata_path()
    if metadata_path.exists():
        try:
            with open(metadata_path, "r") as f:
                return json.load(f)  # type: ignore[no-any-return]
        except json.JSONDecodeError:
            warnings.warn(f"Ignoring a corrupt cache index: {metadata_path}")
    return {}


def _save_cache_metadata(metadata: Dict[str, Any]) -> None:
    """Save cache metadata to file."""
    metadata_path = _get_cache_metadata_path()
    with atomic_open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=2, default=str)


def _build_cache_params(
    variables: List[str],
    start_date: str,
    end_date: str,
    frequency: str,
    source: str,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Build the canonical parameter dict used to derive a cache key."""
    return {
        "variables": sorted(variables),
        "start_date": start_date,
        "end_date": end_date,
        "frequency": frequency,
        "source": source,
        **kwargs,
    }


def _resolve_cache_entry(
    variables: List[str],
    start_date: str,
    end_date: str,
    frequency: str,
    source: str,
    **kwargs: Any,
) -> "tuple[Dict[str, Any], str, Any]":
    """Return (params, cache_key, cache_file) for the given request parameters."""
    params = _build_cache_params(
        variables, start_date, end_date, frequency, source, **kwargs
    )
    cache_key = _generate_cache_key(params)
    cache_file = get_cache_dir() / f"{cache_key}.parquet"
    return params, cache_key, cache_file


def cache_exists(
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    frequency: str,
    source: str = "era5",
    **kwargs: Any,
) -> bool:
    """
    Check if cached data exists for the given parameters.

    Args:
        request_id: Original request identifier
        variables: List of variables requested
        start_date: Start date
        end_date: End date
        frequency: Temporal frequency
        source: Data source ('era5' or 'imd')
        **kwargs: Additional parameters (bounds, resolution, etc.)

    Returns:
        True if cache exists, False otherwise
    """
    _, _, cache_file = _resolve_cache_entry(
        variables, start_date, end_date, frequency, source, **kwargs
    )
    return cache_file.exists()  # type: ignore[no-any-return]


def get_cached_data(
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    frequency: str,
    source: str = "era5",
    **kwargs: Any,
) -> Optional[pd.DataFrame]:
    """
    Retrieve cached data if it exists.

    Args:
        request_id: Original request identifier
        variables: List of variables requested
        start_date: Start date
        end_date: End date
        frequency: Temporal frequency
        source: Data source ('era5' or 'imd')
        **kwargs: Additional parameters

    Returns:
        DataFrame if cache exists, None otherwise
    """
    _, _, cache_file = _resolve_cache_entry(
        variables, start_date, end_date, frequency, source, **kwargs
    )

    if cache_file.exists():
        return pd.read_parquet(cache_file)
    return None


def save_to_cache(
    df: pd.DataFrame,
    request_id: str,
    variables: List[str],
    start_date: str,
    end_date: str,
    frequency: str,
    source: str = "era5",
    **kwargs: Any,
) -> str:
    """
    Save data to cache.

    Args:
        df: DataFrame to cache
        request_id: Original request identifier
        variables: List of variables requested
        start_date: Start date
        end_date: End date
        frequency: Temporal frequency
        source: Data source ('era5' or 'imd')
        **kwargs: Additional parameters

    Returns:
        Cache key (MD5 hash)
    """
    params, cache_key, cache_file = _resolve_cache_entry(
        variables, start_date, end_date, frequency, source, **kwargs
    )

    df.to_parquet(cache_file, index=False)

    metadata = _load_cache_metadata()
    metadata[cache_key] = {
        "request_id": request_id,
        "params": params,
        "created_at": datetime.now().isoformat(),
        "file_size_bytes": cache_file.stat().st_size,
        "n_rows": len(df),
        "n_cols": len(df.columns),
    }
    _save_cache_metadata(metadata)

    return cache_key


def show_cache_info() -> None:
    """
    Display information about the cache directory and its contents.
    """
    cache_dir = get_cache_dir()
    stats = cache_stats()

    print(f"\nCache Directory: {cache_dir}")
    print(f"{'=' * 60}")
    print(f"Total files:     {stats['n_files']}")
    print(f"Total size:      {stats['total_size_mb']:.2f} MB")
    for src in CACHE_SOURCES:
        print(f"{src + ' files:':<17}{stats[f'{src}_files']}")

    if stats["oldest_cache"]:
        print(f"Oldest cache:    {stats['oldest_cache']}")
    if stats["newest_cache"]:
        print(f"Newest cache:    {stats['newest_cache']}")


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime)


def list_cache(source: str = "all") -> pd.DataFrame:
    """
    List all cached files with metadata.

    Args:
        source: One of ``CACHE_SOURCES`` or 'all'

    Returns:
        DataFrame with one row per cache entry; ``start_date``, ``end_date``,
        ``frequency`` and ``n_rows`` are filled for indexed entries only.
    """
    columns = [
        "cache_key",
        "request_id",
        "source",
        "start_date",
        "end_date",
        "frequency",
        "created_at",
        "size_mb",
        "n_rows",
    ]
    rows = []
    for cache_key, info in _load_cache_metadata().items():
        if source != "all" and info["params"].get("source", "era5") != source:
            continue

        rows.append(
            {
                "cache_key": cache_key[:12] + "...",
                "request_id": info["request_id"],
                "source": info["params"].get("source", "era5"),
                "start_date": info["params"]["start_date"],
                "end_date": info["params"]["end_date"],
                "frequency": info["params"]["frequency"],
                "created_at": info["created_at"][:10],
                "size_mb": info["file_size_bytes"] / (1024 * 1024),
                "n_rows": info.get("n_rows", 0),
            }
        )
    for src, path in _source_files(source):
        rows.append(
            {
                "cache_key": path.name,
                "request_id": None,
                "source": src,
                "start_date": None,
                "end_date": None,
                "frequency": None,
                "created_at": _mtime(path).isoformat()[:10],
                "size_mb": path.stat().st_size / (1024 * 1024),
                "n_rows": None,
            }
        )

    return pd.DataFrame(rows, columns=columns)


def cache_stats() -> Dict[str, Any]:
    """
    Get statistics about the cache.

    Returns:
        Dictionary with file counts and sizes, one ``<source>_files`` count
        per source in ``CACHE_SOURCES``, and the oldest and newest dates.
    """
    cache_dir = get_cache_dir()
    metadata = _load_cache_metadata()

    parquet_files = list(cache_dir.glob("*.parquet"))
    source_files = _source_files()
    total_size = sum(f.stat().st_size for f in parquet_files) + sum(
        f.stat().st_size for _, f in source_files
    )

    counts = {src: 0 for src in CACHE_SOURCES}
    for info in metadata.values():
        src = info["params"].get("source", "era5")
        if src in counts:
            counts[src] += 1
    for src, _ in source_files:
        counts[src] += 1

    dates = [info["created_at"] for info in metadata.values()]
    dates += [_mtime(f).isoformat() for _, f in source_files]
    oldest = min(dates) if dates else None
    newest = max(dates) if dates else None

    return {
        "n_files": len(parquet_files) + len(source_files),
        "total_size_bytes": total_size,
        "total_size_mb": total_size / (1024 * 1024),
        **{f"{src}_files": n for src, n in counts.items()},
        "oldest_cache": oldest[:10] if oldest else None,
        "newest_cache": newest[:10] if newest else None,
    }


def clear_cache(
    source: str = "all",
    older_than_days: Optional[int] = None,
    confirm: bool = True,
) -> int:
    """
    Clear cached files.

    Args:
        source: One of ``CACHE_SOURCES`` or 'all'
        older_than_days: Only delete files older than this many days
        confirm: If True, prompt for confirmation before deleting

    Returns:
        Number of files deleted
    """
    cache_dir = get_cache_dir()
    metadata = _load_cache_metadata()

    keys_to_delete = []
    now = datetime.now()

    for cache_key, info in metadata.items():
        if source != "all" and info["params"].get("source", "era5") != source:
            continue

        if older_than_days is not None:
            created = datetime.fromisoformat(info["created_at"])
            age_days = (now - created).days
            if age_days < older_than_days:
                continue

        keys_to_delete.append(cache_key)

    files_to_delete = [
        f
        for _, f in _source_files(source)
        if older_than_days is None or (now - _mtime(f)).days >= older_than_days
    ]

    n_total = len(keys_to_delete) + len(files_to_delete)
    if not n_total:
        print("No cache files match the criteria.")
        return 0

    if confirm:
        print(f"\nAbout to delete {n_total} cache file(s).")
        response = input("Continue? [y/N]: ")
        if response.lower() != "y":
            print("Aborted.")
            return 0

    deleted_count = 0
    for cache_key in keys_to_delete:
        cache_file = cache_dir / f"{cache_key}.parquet"
        if cache_file.exists():
            cache_file.unlink()
            deleted_count += 1
        del metadata[cache_key]
    for f in files_to_delete:
        f.unlink(missing_ok=True)
        deleted_count += 1

    _save_cache_metadata(metadata)
    print(f"Deleted {deleted_count} cache file(s).")
    return deleted_count


def invalidate_cache(cache_key: str) -> bool:
    """
    Invalidate a specific cache entry.

    Args:
        cache_key: The cache key (or partial key) to invalidate

    Returns:
        True if cache was found and deleted, False otherwise
    """
    cache_dir = get_cache_dir()
    metadata = _load_cache_metadata()

    full_key = None
    for key in metadata.keys():
        if key.startswith(cache_key.replace("...", "")):
            full_key = key
            break

    if full_key is None:
        return False

    cache_file = cache_dir / f"{full_key}.parquet"
    if cache_file.exists():
        cache_file.unlink()

    del metadata[full_key]
    _save_cache_metadata(metadata)

    return True
