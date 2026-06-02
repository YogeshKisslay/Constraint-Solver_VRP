"""
OSRM client for real road travel times and distances.

Fetches time (seconds) and distance (meters) matrices via OSRM Table API.
Supports batching (100 locations per request) and local JSON cache.
Route API: returns real-road geometry for visualization.
"""

import json
import math
import os
import hashlib
import urllib.parse
import urllib.request
import urllib.error
from typing import List, Tuple, Optional

# Default OSRM table service (driving profile)
OSRM_BASE = os.environ.get("OSRM_BASE_URL", "http://localhost:5000")
TABLE_SERVICE = "/table/v1/driving"
ROUTE_SERVICE = "/route/v1/driving"
BATCH_SIZE = 100
CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "cache", "osrm")
# Fallback speed (km/h) when cross-block OSRM not requested (batch limit 100)
FALLBACK_SPEED_KMH = 25.0


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate distance in meters between two WGS84 points."""
    R = 6371000  # Earth radius in meters
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(min(1, a)))
    return R * c


def _locations_to_coords(locations: List[Tuple[float, float]]) -> str:
    """Convert list of (lat, lon) to OSRM coords string: lon,lat;lon,lat;..."""
    # OSRM expects longitude,latitude
    return ";".join(f"{lon},{lat}" for lat, lon in locations)


def _cache_key(coords: str) -> str:
    h = hashlib.sha256(coords.encode()).hexdigest()[:16]
    return os.path.join(CACHE_DIR, f"{h}.json")


def _ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)


def _fetch_table(coords: str, base: str = OSRM_BASE) -> dict:
    # OSRM expects coordinates in path: lon,lat;lon,lat;...
    url = f"{base.rstrip('/')}{TABLE_SERVICE}/{urllib.parse.quote(coords, safe='')}?annotations=distance,duration"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())


def _fetch_or_cache(coords: str, base: str = OSRM_BASE) -> dict:
    _ensure_cache_dir()
    path = _cache_key(coords)
    if os.path.isfile(path):
        with open(path, "r") as f:
            return json.load(f)
    data = _fetch_table(coords, base)
    with open(path, "w") as f:
        json.dump(data, f)
    return data


def get_osrm_time_distance_matrix(
    locations: List[Tuple[float, float]],
    base_url: str = OSRM_BASE,
    batch_size: int = BATCH_SIZE,
    use_cache: bool = True,
) -> Tuple[List[List[int]], List[List[int]]]:
    """
    Get travel time (seconds) and distance (meters) matrices from OSRM.

    locations: list of (latitude, longitude) — internal format (lat, lon)
    base_url: OSRM server base, e.g. http://localhost:5000
    batch_size: max locations per table request (default 100)
    use_cache: use local JSON cache for responses

    Returns:
        (distance_matrix_meters, time_matrix_seconds)
        Each matrix is N x N; same order as locations.
        Uses batching for N > batch_size by requesting sub-matrices and merging.
    """
    n = len(locations)
    dist_m = [[0] * n for _ in range(n)]
    time_s = [[0] * n for _ in range(n)]

    if n == 0:
        return dist_m, time_s

    def do_request(indices: List[int]) -> dict:
        coords = _locations_to_coords([locations[i] for i in indices])
        if use_cache:
            return _fetch_or_cache(coords, base_url)
        return _fetch_table(coords, base_url)

    if n <= batch_size:
        # Single request: full table
        data = do_request(list(range(n)))
        durations = data.get("durations") or []
        distances = data.get("distances") or []
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                if durations and i < len(durations) and j < len(durations[i]):
                    time_s[i][j] = int(durations[i][j] or 0)
                if distances and i < len(distances) and j < len(distances[i]):
                    dist_m[i][j] = int(distances[i][j] or 0)
        return dist_m, time_s

    # Batched: request row-blocks of size batch_size
    # OSRM Table API needs at least 2 coordinates; skip single-point batches
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        block = list(range(start, end))
        if len(block) < 2:
            # Single-point batch → skip OSRM; cross-block haversine will fill those cells
            continue
        sub_locs = [locations[i] for i in block]
        coords = _locations_to_coords(sub_locs)
        if use_cache:
            data = _fetch_or_cache(coords, base_url)
        else:
            data = _fetch_table(coords, base_url)
        durations = data.get("durations") or []
        distances = data.get("distances") or []
        for ii, i in enumerate(block):
            for jj, j in enumerate(block):
                if i == j:
                    continue
                if durations and ii < len(durations) and jj < len(durations[ii]):
                    time_s[i][j] = int(durations[ii][jj] or 0)
                if distances and ii < len(distances) and jj < len(distances[ii]):
                    dist_m[i][j] = int(distances[ii][jj] or 0)

    # Cross-blocks: strictly ≤batch_size per call, so we cannot request block_i + block_j (200).
    # Fill cross-blocks with haversine distance and fallback speed for time.
    for i in range(n):
        for j in range(n):
            if i == j or dist_m[i][j] > 0:
                continue
            lat1, lon1 = locations[i]
            lat2, lon2 = locations[j]
            d = _haversine_meters(lat1, lon1, lat2, lon2)
            dist_m[i][j] = int(round(d))
            # time (seconds) = distance_m / 1000 / speed_kmh * 3600
            time_s[i][j] = int(round(d / 1000.0 / FALLBACK_SPEED_KMH * 3600))
    return dist_m, time_s


def get_route_geometry(
    waypoints: List[Tuple[float, float]],
    base_url: str = OSRM_BASE,
) -> Optional[List[List[float]]]:
    """
    Get real-road geometry for an ordered list of waypoints via OSRM Route API.

    waypoints: list of (latitude, longitude) in visit order
    base_url: OSRM server base, e.g. http://localhost:5000

    Returns:
        List of [lat, lon] following roads, or None on failure.
        Empty or single-point waypoints return None.
    """
    if not waypoints or len(waypoints) < 2:
        return None
    coords = _locations_to_coords(waypoints)
    url = f"{base_url.rstrip('/')}{ROUTE_SERVICE}/{urllib.parse.quote(coords, safe='')}?overview=full&geometries=geojson"
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode())
        routes = data.get("routes") or []
        if not routes:
            return None
        geom = routes[0].get("geometry")
        if not geom or geom.get("type") != "LineString":
            return None
        # GeoJSON coordinates are [lon, lat]; convert to [lat, lon] for Leaflet/our format
        coords_list = geom.get("coordinates") or []
        return [[float(c[1]), float(c[0])] for c in coords_list]
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, KeyError, TypeError, IndexError):
        return None
