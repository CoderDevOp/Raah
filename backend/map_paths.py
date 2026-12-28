"""Shapes for the map: where trains and road vehicles actually go.

This only affects how the route is drawn. It does not change any time or fare.
"""
import requests

from backend.build_db import read_csv
from backend.live_apis import HEADERS, TIMEOUT_SECONDS, remember

ROUTE_URL = "https://router.project-osrm.org/route/v1/driving/"
_shapes_seen = {}

# ---------- LOAD TRAIN PATHS ----------
# The towns each train passes, and the order of its stops.
_towns = {}
for _row in read_csv("rail_paths.csv"):
    _towns.setdefault(_row["route_id"], []).append(
        (int(_row["after_stop"]), [float(_row["lat"]), float(_row["lon"])]))
_stop_numbers = {(r["route_id"], r["station_id"]): int(r["seq"]) for r in read_csv("route_stops.csv")}


# ---------- TRAIN PATH ----------
# Lists the towns between two stops. For a return train, the list is reversed.
def train_path(route_id, from_station, to_station):
    a = _stop_numbers[route_id, from_station]
    b = _stop_numbers[route_id, to_station]
    path = [point for after, point in _towns.get(route_id, []) if min(a, b) <= after < max(a, b)]
    return path if a < b else path[::-1]


# ---------- ROAD PATH ----------
# Asks OSRM for the road a taxi or bus would follow. Returns None if it fails.
def road_path(from_lat, from_lon, to_lat, to_lon, detailed):
    points = f"{from_lon:.5f},{from_lat:.5f};{to_lon:.5f},{to_lat:.5f}"
    if points in _shapes_seen:
        return _shapes_seen[points]
    try:
        reply = requests.get(ROUTE_URL + points, timeout=TIMEOUT_SECONDS, headers=HEADERS,
                             params={"geometries": "geojson",
                                     "overview": "full" if detailed else "simplified"})
        reply.raise_for_status()
        line = reply.json()["routes"][0]["geometry"]["coordinates"]
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None
    path = [[lat, lon] for lon, lat in line]
    remember(_shapes_seen, points, path)
    return path
