import json
import logging
from typing import Any, Dict, List, Tuple

import requests

from .logging_utils import get_logger

logger = get_logger(level=logging.DEBUG)


def set_v_geoj_utl(verbosity: int) -> None:
    if verbosity == 0:
        logger.setLevel(logging.WARNING)

    elif verbosity == 1:
        logger.setLevel(logging.INFO)

    elif verbosity == 2:
        logger.setLevel(logging.DEBUG)

    else:
        logger.setLevel(logging.WARNING)


def extract_coords_from_geometry(geometry: Dict[str, Any]) -> List[List[float]]:
    """Extract all coordinates from a GeoJSON geometry object."""
    coords: List[List[float]] = []
    geom_type = geometry["type"]

    if geom_type == "Point":
        coords.append(geometry["coordinates"])
    elif geom_type == "MultiPoint" or geom_type == "LineString":
        coords.extend(geometry["coordinates"])
    elif geom_type == "MultiLineString" or geom_type == "Polygon":
        for line in geometry["coordinates"]:
            coords.extend(line)
    elif geom_type == "MultiPolygon":
        for polygon in geometry["coordinates"]:
            for line in polygon:
                coords.extend(line)
    elif geom_type == "GeometryCollection":
        for geom in geometry["geometries"]:
            coords.extend(extract_coords_from_geometry(geom))

    return coords


def get_bounding_box(geojson_data: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """
    Extract the bounding box (west, south, east, north) from a GeoJSON object.

    Args:
        geojson_data: A GeoJSON object (loaded as a Python dictionary)

    Returns:
        Tuple of (west, south, east, north) coordinates
    """
    # from the coordinates, as R's sf::st_bbox(); a stored "bbox" can be 3-D or stale
    all_coords: List[List[float]] = []

    if geojson_data["type"] == "Feature":
        all_coords.extend(extract_coords_from_geometry(geojson_data["geometry"]))
    elif geojson_data["type"] == "FeatureCollection":
        for feature in geojson_data["features"]:
            all_coords.extend(extract_coords_from_geometry(feature["geometry"]))
    else:
        all_coords.extend(extract_coords_from_geometry(geojson_data))

    if not all_coords:
        raise ValueError("No coordinates found in the GeoJSON data")

    lons: List[float] = [coord[0] for coord in all_coords]
    lats: List[float] = [coord[1] for coord in all_coords]

    west: float = min(lons)
    east: float = max(lons)
    south: float = min(lats)
    north: float = max(lats)

    return (west, south, east, north)


def load_json_with_encoding(file_path: str) -> Dict[str, Any]:
    """
    Load a JSON file from local path or URL with appropriate encoding detection.

    Args:
        file_path: Path or URL to the JSON file

    Returns:
        Parsed JSON data as a dictionary

    Raises:
        ValueError: If the file cannot be parsed as JSON
    """
    encodings = ["utf-8", "utf-16", "latin-1", "cp1252"]

    if file_path.startswith("http://") or file_path.startswith("https://"):
        try:
            response = requests.get(file_path, timeout=10)
            response.raise_for_status()
            raw_content = response.content  # Cache the response content
            for encoding in encodings:
                try:
                    content = raw_content.decode(encoding)
                except UnicodeDecodeError:
                    continue
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    logging.debug(
                        f"Successfully loaded JSON from URL with {encoding} encoding"
                    )
                    return parsed
        except requests.exceptions.RequestException as e:
            raise ValueError(f"Network error while fetching JSON from URL: {e}")
    else:
        for encoding in encodings:
            try:
                with open(file_path, "r", encoding=encoding) as f:
                    parsed = json.load(f)
                if isinstance(parsed, dict):
                    logging.debug(
                        f"Successfully loaded JSON file with {encoding} encoding"
                    )
                    return parsed
            except UnicodeDecodeError:
                continue
            except json.JSONDecodeError:
                continue
            except Exception:
                continue

    raise ValueError(
        f"Could not load JSON from {file_path} with any supported encoding"
    )


def is_valid_geojson(json_data: Dict[str, Any]) -> bool:
    """
    Check if the provided JSON data is valid GeoJSON.

    Args:
        json_data: Parsed JSON data

    Returns:
        True if it's valid GeoJSON, False otherwise
    """
    if not isinstance(json_data, dict):
        return False

    if "type" not in json_data:
        return False

    valid_types = [
        "FeatureCollection",
        "Feature",
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    ]

    if json_data["type"] not in valid_types:
        return False

    if json_data["type"] == "FeatureCollection":
        return "features" in json_data and isinstance(json_data["features"], list)

    elif json_data["type"] == "Feature":
        return "geometry" in json_data and isinstance(json_data["geometry"], dict)

    elif json_data["type"] in [
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
    ]:
        return "coordinates" in json_data

    elif json_data["type"] == "GeometryCollection":
        return "geometries" in json_data and isinstance(json_data["geometries"], list)

    return False


def convert_to_geojson(json_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convert various JSON formats to valid GeoJSON.

    This function tries to intelligently convert different JSON structures
    to proper GeoJSON format based on the content.

    Args:
        json_data: The parsed JSON data

    Returns:
        A valid GeoJSON dictionary

    Raises:
        ValueError: If the JSON cannot be converted to GeoJSON
    """
    if "type" in json_data:
        if json_data["type"] in ["Feature", "FeatureCollection"]:
            # Try to fix common issues
            if json_data["type"] == "FeatureCollection" and "features" not in json_data:
                json_data["features"] = []

            if json_data["type"] == "Feature" and "geometry" not in json_data:
                raise ValueError(
                    "Feature missing geometry and cannot be automatically fixed"
                )

            return json_data

    if "coordinates" in json_data:
        return {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": json_data["coordinates"],
            },
            "properties": {},
        }

    bbox_value = json_data.get("bbox")
    if isinstance(bbox_value, list) and len(bbox_value) in (4, 6):
        # a 3-D bbox is [west, south, min height, east, north, max height]
        w, s_, e, n = (
            bbox_value[i]
            for i in ((0, 1, 2, 3) if len(bbox_value) == 4 else (0, 1, 3, 4))
        )
        return create_geojson_from_bbox(float(w), float(s_), float(e), float(n))

    keys = [k.lower() for k in json_data.keys()]
    if all(k in keys for k in ["north", "south", "east", "west"]):
        idx = {k: keys.index(k) for k in ["north", "south", "east", "west"]}
        actual_keys = list(json_data.keys())
        north = json_data[actual_keys[idx["north"]]]
        south = json_data[actual_keys[idx["south"]]]
        east = json_data[actual_keys[idx["east"]]]
        west = json_data[actual_keys[idx["west"]]]
        return create_geojson_from_bbox(west, south, east, north)

    raise ValueError("Cannot automatically convert the provided JSON to GeoJSON format")


def create_geojson_from_bbox(
    west: float, south: float, east: float, north: float
) -> Dict[str, Any]:
    """
    Create a GeoJSON polygon from bounding box coordinates.

    Args:
        west: Western longitude
        south: Southern latitude
        east: Eastern longitude
        north: Northern latitude

    Returns:
        A GeoJSON Feature with a Polygon geometry
    """
    coordinates = [
        [
            [west, south],
            [east, south],
            [east, north],
            [west, north],
            [west, south],
        ]
    ]

    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": coordinates},
        "properties": {
            "description": (f"Bounding box: N:{north}, W:{west}, S:{south}, E:{east}")
        },
    }
