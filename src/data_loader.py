"""
Load real VRP data from JSON and convert to solver format.

Expects Bengaluru-style JSON with warehouse (latitude, longitude),
orders (latitude, longitude, demand, time_window, service_time),
vehicles (capacity, working_hours).
Validates lat/lon bounds, capacity > 0, working hours and time windows.
"""

import json
from typing import Tuple, List, Dict, Any

# Bengaluru bounds (validation)
LAT_MIN, LAT_MAX = 12.8, 13.2
LON_MIN, LON_MAX = 77.4, 77.8


class ValidationError(ValueError):
    """Raised when input data fails validation."""
    pass


def _validate_lat_lon(lat: float, lon: float, label: str) -> None:
    if not (LAT_MIN <= lat <= LAT_MAX):
        raise ValidationError(f"{label}: latitude {lat} outside bounds [{LAT_MIN}, {LAT_MAX}]")
    if not (LON_MIN <= lon <= LON_MAX):
        raise ValidationError(f"{label}: longitude {lon} outside bounds [{LON_MIN}, {LON_MAX}]")


def _validate_working_hours(wh: Any, label: str) -> Tuple[float, float]:
    if not isinstance(wh, (list, tuple)) or len(wh) != 2:
        raise ValidationError(f"{label}: working_hours must be [start, end]")
    start, end = float(wh[0]), float(wh[1])
    if start >= end:
        raise ValidationError(f"{label}: working_hours start must be < end")
    return start, end


def _validate_time_window(tw: Any, label: str) -> Tuple[float, float]:
    if not isinstance(tw, (list, tuple)) or len(tw) != 2:
        raise ValidationError(f"{label}: time_window must be [start, end]")
    start, end = float(tw[0]), float(tw[1])
    if start >= end:
        raise ValidationError(f"{label}: time_window start must be < end")
    return start, end


def load_real_data(filename: str) -> Tuple[Dict, List[Dict], List[Dict]]:
    """
    Load warehouse, orders, vehicles from JSON and convert to solver format.

    Expects:
      - warehouse: { id, name, latitude, longitude }  (no "location" key)
      - orders: [ { id, latitude, longitude, demand, time_window, service_time? } ]
      - vehicles: [ { id, capacity, working_hours, start_location?, end_location? } ]

    Returns:
      (warehouse, orders, vehicles) where:
      - warehouse["location"] = (latitude, longitude)
      - order["location"] = (latitude, longitude), order["time_window"] = (s, e),
        order["demand"] negative for delivery
      - vehicle["working_hours"] = (start, end), capacity > 0
    """
    with open(filename, "r", encoding="utf-8") as f:
        raw = json.load(f)

    wh_raw = raw.get("warehouse")
    if not wh_raw:
        raise ValidationError("Missing 'warehouse' in JSON")
    lat = float(wh_raw["latitude"])
    lon = float(wh_raw["longitude"])
    _validate_lat_lon(lat, lon, "warehouse")
    warehouse = {
        "id": wh_raw.get("id", 0),
        "name": wh_raw.get("name", "Warehouse"),
        "location": (lat, lon),
    }

    orders_raw = raw.get("orders", [])
    orders = []
    for i, o in enumerate(orders_raw):
        lat = float(o["latitude"])
        lon = float(o["longitude"])
        _validate_lat_lon(lat, lon, f"orders[{i}]")
        tw = _validate_time_window(o.get("time_window", [8.0, 18.0]), f"orders[{i}]")
        demand_raw = o.get("demand", 1)
        demand = int(demand_raw) if isinstance(demand_raw, (int, float)) else 1
        if demand <= 0:
            raise ValidationError(f"orders[{i}]: demand must be > 0 (got {demand})")
        # Solver expects negative demand for delivery-only
        demand = -abs(demand)
        st = o.get("service_time", 0.25)
        st = float(st)
        orders.append({
            "id": o.get("id", i + 1),
            "location": (lat, lon),
            "demand": demand,
            "time_window": tw,
            "service_time": st,
            "type": "delivery",
        })

    vehicles_raw = raw.get("vehicles", [])
    vehicles = []
    for i, v in enumerate(vehicles_raw):
        cap = int(v.get("capacity", 100))
        if cap <= 0:
            raise ValidationError(f"vehicles[{i}]: capacity must be > 0 (got {cap})")
        wh = _validate_working_hours(v.get("working_hours", [8.0, 18.0]), f"vehicles[{i}]")
        break_after = v.get("break_after_hours")
        break_dur = v.get("break_duration_minutes")
        if break_after is not None:
            break_after = float(break_after)
            if break_after < 0:
                raise ValidationError(f"vehicles[{i}]: break_after_hours must be >= 0")
        if break_dur is not None:
            break_dur = float(break_dur)
            if break_dur <= 0:
                raise ValidationError(f"vehicles[{i}]: break_duration_minutes must be > 0")
        vehicles.append({
            "id": v.get("id", i + 1),
            "capacity": cap,
            "working_hours": wh,
            "break_after_hours": break_after,
            "break_duration_minutes": break_dur,
        })

    return warehouse, orders, vehicles
