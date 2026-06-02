"""
VROOM solver: build input from our data, call VROOM API, parse output to same shape as OR-Tools.

Uses precomputed OSRM matrices from create_data_model (same as OR-Tools flow).
VROOM API expects durations in seconds, distances in meters when using custom matrix.
"""

import json
import os
import urllib.request
import urllib.error
from typing import Dict, List, Any, Optional, Tuple

# Default VROOM API URL (e.g. vroom-api Docker on port 3000)
VROOM_API_URL = "http://localhost:3000"
# Timeout in seconds for POST (full 1000×50 can take 30+ min); override with VROOM_TIMEOUT
DEFAULT_VROOM_TIMEOUT = 3600
# Batch sizes for batched solve; defaults set in main_vroom for small batches
DEFAULT_BATCH_ORDERS = 200
DEFAULT_BATCH_VEHICLES = 10


def _slice_data_for_batch(
    data: Dict,
    order_start: int,
    order_end: int,
    vehicle_start: int,
    vehicle_end: int,
) -> Dict:
    """Build a data dict for a subset of orders and vehicles (for batched VROOM solve)."""
    inds = [0] + list(range(1 + order_start, 1 + order_end))
    orders_b = data["orders"][order_start:order_end]
    return {
        "distance_matrix": [[data["distance_matrix"][i][j] for j in inds] for i in inds],
        "time_matrix": [[data["time_matrix"][i][j] for j in inds] for i in inds],
        "demands": [0] + [o["demand"] for o in orders_b],
        "vehicle_capacities": data["vehicle_capacities"][vehicle_start:vehicle_end],
        "num_vehicles": vehicle_end - vehicle_start,
        "depot": 0,
        "time_windows": [data["time_windows"][i] for i in inds],
        "service_times": [data["service_times"][i] for i in inds],
        "vehicle_working_hours": data["vehicle_working_hours"][vehicle_start:vehicle_end],
        "locations": [data["locations"][i] for i in inds],
        "warehouse": data["warehouse"],
        "orders": orders_b,
        "vehicles": data["vehicles"][vehicle_start:vehicle_end],
        "pickup_delivery_pairs": {},
    }


def _slice_data_for_rescue(
    data: Dict, order_indices: List[int], vehicle_indices: Optional[List[int]] = None
) -> Dict:
    """Build a data dict with only the given order indices and given vehicles (for rescue pass)."""
    if not order_indices:
        raise ValueError("order_indices must be non-empty")
    n_vehicles = data["num_vehicles"]
    if vehicle_indices is None:
        vehicle_indices = list(range(n_vehicles))
    inds = [0] + [1 + i for i in order_indices]
    orders_b = [data["orders"][i] for i in order_indices]
    return {
        "distance_matrix": [[data["distance_matrix"][i][j] for j in inds] for i in inds],
        "time_matrix": [[data["time_matrix"][i][j] for j in inds] for i in inds],
        "demands": [0] + [data["orders"][i]["demand"] for i in order_indices],
        "vehicle_capacities": [data["vehicle_capacities"][v] for v in vehicle_indices],
        "num_vehicles": len(vehicle_indices),
        "depot": 0,
        "time_windows": [data["time_windows"][i] for i in inds],
        "service_times": [data["service_times"][i] for i in inds],
        "vehicle_working_hours": [data["vehicle_working_hours"][v] for v in vehicle_indices],
        "locations": [data["locations"][i] for i in inds],
        "warehouse": data["warehouse"],
        "orders": orders_b,
        "vehicles": [data["vehicles"][v] for v in vehicle_indices],
        "pickup_delivery_pairs": {},
    }


def _get_unassigned_job_ids(vroom_response: Dict) -> List[int]:
    """Extract unassigned job IDs from VROOM API response (job id = order id in our data)."""
    unassigned = vroom_response.get("unassigned") or []
    ids = []
    for u in unassigned:
        if isinstance(u, dict) and "id" in u:
            ids.append(int(u["id"]))
        elif isinstance(u, (int, float)):
            ids.append(int(u))
    return ids


def _extract_departure_return_per_vehicle(
    vroom_response: Dict, data: Dict
) -> Dict[int, Tuple[int, int]]:
    """
    Extract departure and return time (seconds from midnight) per vehicle from raw VROOM response.
    Returns dict: vehicle_id (0-based) -> (departure_sec, return_sec).
    Used for two-pass break logic (break after departure+break_after, end before return).
    """
    result: Dict[int, Tuple[int, int]] = {}
    routes_raw = vroom_response.get("routes") or []
    vehicles_raw = data.get("vehicles") or []
    for r in routes_raw:
        steps = r.get("steps") or (r.get("route") or {}).get("steps") or []
        if not steps:
            continue
        # Vehicle id in VROOM response is typically 0-based
        v_id = r.get("vehicle", r.get("id", len(result)))
        if isinstance(v_id, (int, float)):
            v_id = int(v_id)
        else:
            v_id = len(result)
        departure_sec = steps[0].get("arrival", 0) or 0
        return_sec = steps[-1].get("arrival", 0) or 0
        result[v_id] = (departure_sec, return_sec)
    return result


def build_vroom_input(
    data: Dict,
    osrm_base_url: Optional[str] = None,
    include_breaks: bool = True,
    vehicle_break_windows: Optional[Dict[int, Tuple[int, int]]] = None,
) -> Dict:
    """
    Build VROOM API input from our data dict (from create_data_model).
    Uses custom matrix: durations (seconds) and distances (meters).

    When vehicle_break_windows is provided (vehicle_id 0-based -> (start_sec, end_sec)),
    breaks use those windows (OR-Tools style: after departure+break_after, before return).
    When include_breaks is False, no breaks are added (for first pass of two-pass solve).
    """
    n = len(data["locations"])
    num_vehicles = data["num_vehicles"]
    depot = data["depot"]
    time_matrix = data["time_matrix"]
    distance_matrix = data["distance_matrix"]
    durations = [[int(time_matrix[i][j] * 36) for j in range(n)] for i in range(n)]
    distances = [[int(distance_matrix[i][j] * 10) for j in range(n)] for i in range(n)]
    vehicle_working_hours = data["vehicle_working_hours"]
    vehicles_raw = data.get("vehicles") or []

    vehicles = []
    for v_id in range(num_vehicles):
        wh = vehicle_working_hours[v_id]
        start_sec = int(wh[0] * 36)
        end_sec = int(wh[1] * 36)
        cap = data["vehicle_capacities"][v_id]
        veh = {
            "id": v_id,
            "start_index": depot,
            "end_index": depot,
            "capacity": [cap],
            "time_window": [start_sec, end_sec],
        }
        if include_breaks and v_id < len(vehicles_raw):
            v = vehicles_raw[v_id]
            break_after = v.get("break_after_hours")
            break_dur_min = v.get("break_duration_minutes")
            if break_after is not None and break_dur_min is not None and break_dur_min > 0:
                break_dur_sec = int(break_dur_min * 60)
                if vehicle_break_windows is not None and v_id in vehicle_break_windows:
                    # OR-Tools style: break after departure+break_after, end before return
                    b_start, b_end = vehicle_break_windows[v_id]
                    if b_end > b_start:
                        veh["breaks"] = [{
                            "id": v_id,
                            "time_windows": [[b_start, b_end]],
                            "duration": break_dur_sec,
                        }]
                else:
                    # Fallback: shift_start + break_after (used when no two-pass)
                    wh_start_h = wh[0] / 100.0
                    wh_end_h = wh[1] / 100.0
                    break_start_min_sec = int((wh_start_h + break_after) * 3600)
                    break_end_max_sec = int((wh_end_h - break_dur_min / 60.0) * 3600)
                    if break_end_max_sec > break_start_min_sec:
                        veh["breaks"] = [{
                            "id": v_id,
                            "time_windows": [[break_start_min_sec, break_end_max_sec]],
                            "duration": break_dur_sec,
                        }]
        vehicles.append(veh)

    jobs = []
    for idx, order in enumerate(data["orders"]):
        location_index = idx + 1
        tw = order["time_window"]
        tw_start_sec = int(tw[0] * 3600)
        tw_end_sec = int(tw[1] * 3600)
        service_sec = int(order["service_time"] * 3600)
        delivery_amount = abs(order["demand"])
        jobs.append({
            "id": order["id"],
            "location_index": location_index,
            "delivery": [delivery_amount],
            "time_windows": [[tw_start_sec, tw_end_sec]],
            "service": service_sec,
        })

    return {
        "vehicles": vehicles,
        "jobs": jobs,
        "matrices": {
            "car": {
                "durations": durations,
                "distances": distances,
            }
        },
    }


def _has_break_params(data: Dict) -> bool:
    """True if any vehicle has break_after_hours and break_duration_minutes."""
    vehicles_raw = data.get("vehicles") or []
    for v in vehicles_raw:
        if v.get("break_after_hours") is not None and v.get("break_duration_minutes") is not None and (v.get("break_duration_minutes") or 0) > 0:
            return True
    return False


def solve_vroom_with_breaks(
    data: Dict,
    api_url: Optional[str] = None,
    timeout: Optional[int] = None,
) -> Tuple[Optional[Dict], Optional[str]]:
    """
    Solve VROOM with OR-Tools-style break logic when breaks are configured:
    break after (departure + break_after), end before (return - break_duration).
    Uses two-pass for breaks when configured: first solve without breaks, then re-solve with per-vehicle break windows.
    """
    if not _has_break_params(data):
        vroom_input = build_vroom_input(data, include_breaks=True, vehicle_break_windows=None)
        return solve_vroom(vroom_input, api_url=api_url, timeout=timeout)

    vroom_input1 = build_vroom_input(data, include_breaks=False)
    resp1, err = solve_vroom(vroom_input1, api_url=api_url, timeout=timeout)
    if not resp1:
        return None, err or "First pass (no breaks) failed"

    dep_ret = _extract_departure_return_per_vehicle(resp1, data)
    vehicles_raw = data.get("vehicles") or []
    vehicle_break_windows = {}
    for v_id, (dep_sec, ret_sec) in dep_ret.items():
        if v_id >= len(vehicles_raw):
            continue
        v = vehicles_raw[v_id]
        break_after = v.get("break_after_hours")
        break_dur_min = v.get("break_duration_minutes")
        if break_after is None or break_dur_min is None or break_dur_min <= 0:
            continue
        break_after_sec = int(break_after * 3600)
        break_dur_sec = int(break_dur_min * 60)
        start_sec = dep_sec + break_after_sec
        end_sec = ret_sec - break_dur_sec
        if end_sec > start_sec:
            vehicle_break_windows[v_id] = (start_sec, end_sec)

    vroom_input2 = build_vroom_input(data, include_breaks=True, vehicle_break_windows=vehicle_break_windows)
    return solve_vroom(vroom_input2, api_url=api_url, timeout=timeout)


def solve_vroom(
    vroom_input: Dict, api_url: Optional[str] = None, timeout: Optional[int] = None
) -> Tuple[Optional[Dict], Optional[str]]:
    """Call VROOM API (POST JSON). Returns (response_dict, None) on success or (None, error_message) on failure."""
    url = (api_url or VROOM_API_URL).rstrip("/")
    if timeout is None:
        try:
            timeout = int(os.environ.get("VROOM_TIMEOUT", DEFAULT_VROOM_TIMEOUT))
        except ValueError:
            timeout = DEFAULT_VROOM_TIMEOUT
    body = json.dumps(vroom_input).encode("utf-8")
    # vroom-express / vroom-docker expect POST to base URL (http://localhost:3000), not /solve
    try:
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode()), None
    except urllib.error.HTTPError as e:
        try:
            body_read = e.read().decode()[:500]
        except Exception:
            body_read = ""
        return None, f"HTTP {e.code} {e.reason}: {body_read}"
    except urllib.error.URLError as e:
        return None, f"Connection error: {e.reason}"
    except (json.JSONDecodeError, OSError) as e:
        return None, str(e)


def solve_vroom_batched(
    data: Dict,
    api_url: Optional[str] = None,
    timeout: Optional[int] = None,
    batch_orders: Optional[int] = None,
    batch_vehicles: Optional[int] = None,
) -> Tuple[Optional[Dict], Optional[str]]:
    """Solve in batches; merge results; rescue pass for unserved orders using idle vehicles."""
    n_orders = len(data["orders"])
    n_vehicles = data["num_vehicles"]
    bo = batch_orders if batch_orders is not None else int(os.environ.get("VROOM_BATCH_ORDERS", DEFAULT_BATCH_ORDERS))
    bv = batch_vehicles if batch_vehicles is not None else int(os.environ.get("VROOM_BATCH_VEHICLES", DEFAULT_BATCH_VEHICLES))
    bo = max(1, min(bo, n_orders))
    bv = max(1, min(bv, n_vehicles))

    merged_routes = []
    total_distance = 0.0
    total_time = 0.0
    all_orders_served = set()
    order_batches = [(i * bo, min((i + 1) * bo, n_orders)) for i in range((n_orders + bo - 1) // bo)]
    vehicle_batches = [(i * bv, min((i + 1) * bv, n_vehicles)) for i in range((n_vehicles + bv - 1) // bv)]
    num_batches = max(len(order_batches), len(vehicle_batches))

    for b in range(num_batches):
        o_start, o_end = order_batches[b % len(order_batches)]
        v_start, v_end = vehicle_batches[b % len(vehicle_batches)]
        if o_start >= o_end or v_start >= v_end:
            continue
        data_b = _slice_data_for_batch(data, o_start, o_end, v_start, v_end)
        resp, err = solve_vroom_with_breaks(data_b, api_url=api_url, timeout=timeout)
        if not resp:
            return None, err or f"Batch {b + 1}/{num_batches} failed"
        solution_b = parse_vroom_output(resp, data_b)
        if not solution_b:
            return None, f"Batch {b + 1}/{num_batches} parse failed"
        for route in solution_b["routes"]:
            route["vehicle_id"] = v_start + route["vehicle_id"]
            for stop in route["stops"]:
                ni = stop["node_index"]
                stop["node_index"] = 0 if ni == 0 else (o_start + ni)
                if ni > 0:
                    all_orders_served.add(o_start + ni - 1)
            merged_routes.append(route)
        total_distance += solution_b["total_distance"]
        total_time += solution_b["total_time"]

    # Rescue pass: unserved orders using idle vehicles
    unserved = set(range(n_orders)) - all_orders_served
    if unserved:
        used_vehicle_ids_so_far = {r["vehicle_id"] for r in merged_routes}
        idle_vehicle_indices = [i for i in range(n_vehicles) if (i + 1) not in used_vehicle_ids_so_far]
        order_indices_rescue = sorted(unserved)
        vehicle_indices_rescue = idle_vehicle_indices
        try:
            data_rescue = _slice_data_for_rescue(data, order_indices_rescue, vehicle_indices_rescue) if vehicle_indices_rescue else None
        except ValueError:
            data_rescue = None
        if data_rescue:
            resp_rescue, _ = solve_vroom_with_breaks(data_rescue, api_url=api_url, timeout=timeout)
            if resp_rescue:
                solution_rescue = parse_vroom_output(resp_rescue, data_rescue)
                if solution_rescue and solution_rescue["routes"]:
                    for route in solution_rescue["routes"]:
                        local_v = route["vehicle_id"]
                        route["vehicle_id"] = vehicle_indices_rescue[local_v - 1] + 1
                        for stop in route["stops"]:
                            ni = stop["node_index"]
                            if ni > 0:
                                global_idx = order_indices_rescue[ni - 1]
                                stop["node_index"] = global_idx + 1
                                all_orders_served.add(global_idx)
                        merged_routes.append(route)
                    total_distance += solution_rescue["total_distance"]
                    total_time += solution_rescue["total_time"]

    used_vehicle_ids = {r["vehicle_id"] for r in merged_routes}
    for v_id in range(1, n_vehicles + 1):
        if v_id not in used_vehicle_ids:
            cap = data["vehicle_capacities"][v_id - 1] if v_id <= len(data["vehicle_capacities"]) else 150
            merged_routes.append({
                "vehicle_id": v_id,
                "route": ["Warehouse", "Warehouse"],
                "distance": 0.0,
                "time": 0.0,
                "load": 0,
                "capacity": cap,
                "capacity_used_pct": 0.0,
                "stops": [
                    {"location": "Warehouse", "node_index": 0, "arrival": 0.0, "departure": 0.0, "load": 0},
                    {"location": "Warehouse", "node_index": 0, "arrival": 0.0, "departure": 0.0, "load": 0},
                ],
                "return_time": 0.0,
                "breaks": [],
            })
    merged_routes.sort(key=lambda r: r["vehicle_id"])

    return {
        "routes": merged_routes,
        "total_distance": total_distance,
        "total_time": total_time,
        "orders_served": len(all_orders_served),
        "total_orders": n_orders,
        "all_orders_served": len(all_orders_served) == n_orders,
        "average_utilization": sum(r["capacity_used_pct"] for r in merged_routes) / len(merged_routes) if merged_routes else 0,
    }, None


def _job_id_from_step(step: Dict) -> Optional[int]:
    j = step.get("job")
    if j is None:
        return None
    if isinstance(j, int):
        return j
    if isinstance(j, dict):
        return j.get("id")
    return None


def parse_vroom_output(vroom_response: Optional[Dict], data: Dict) -> Optional[Dict]:
    """Parse VROOM API response into the same solution_data shape as solver.extract_solution."""
    if not vroom_response or not isinstance(vroom_response, dict):
        return None
    routes_raw = vroom_response.get("routes") or []
    if not routes_raw:
        return None

    orders_by_id = {o["id"]: (i, o) for i, o in enumerate(data["orders"])}

    def order_id_to_node_index(job_id: Optional[int]) -> int:
        if job_id is None:
            return 0
        for i, o in enumerate(data["orders"]):
            if o["id"] == job_id:
                return i + 1
        return 0

    total_distance = 0.0
    total_time = 0.0
    all_orders_served = set()
    routes = []
    demands = data["demands"]

    for r in routes_raw:
        steps = r.get("steps") or (r.get("route") or {}).get("steps") or []
        vehicle_capacity = data["vehicle_capacities"][len(routes) % len(data["vehicle_capacities"])]
        route_names = []
        stops = []
        route_breaks = []
        return_time = 0.0
        total_route_demand = 0

        for step in steps:
            step_type = step.get("type") or step.get("step_type")
            location_index = step.get("location_index", 0)
            arrival_sec = step.get("arrival", 0) or 0
            duration_sec = step.get("duration", 0) or 0
            departure_sec = arrival_sec + duration_sec
            arrival_h = arrival_sec / 3600.0
            departure_h = departure_sec / 3600.0

            if step_type == "break":
                route_breaks.append({
                    "start": arrival_h,
                    "end": arrival_h + duration_sec / 3600.0,
                    "duration_minutes": round(duration_sec / 60),
                })
                continue
            if step_type == "start":
                location_name = "Warehouse"
                node_index = 0
                display_load = 0
            elif step_type == "end":
                location_name = "Warehouse"
                node_index = 0
                return_time = arrival_h
                display_load = 0
            else:
                job_id = _job_id_from_step(step)
                node_index = order_id_to_node_index(job_id) if job_id is not None else location_index
                order = data["orders"][node_index - 1] if 1 <= node_index <= len(data["orders"]) else None
                location_name = f"Delivery {order['id']}" if order and order.get("type") == "delivery" else f"Order {job_id or node_index}"
                if node_index > 0:
                    all_orders_served.add(node_index - 1)
                demand_at_stop = abs(demands[node_index]) if node_index < len(demands) else 0
                total_route_demand += demand_at_stop
                display_load = 0

            route_names.append(location_name)
            stops.append({
                "location": location_name,
                "node_index": node_index,
                "arrival": arrival_h,
                "departure": departure_h,
                "load": display_load,
                "_job_id": _job_id_from_step(step) if step_type == "job" else None,
            })

        if stops:
            stops[0]["load"] = total_route_demand
        cumulative_delivered = 0
        for stop in stops:
            if stop.get("_job_id") is not None and stop["_job_id"] in orders_by_id:
                _, ord_obj = orders_by_id[stop["_job_id"]]
                d = abs(ord_obj["demand"])
                stop["load"] = total_route_demand - cumulative_delivered - d
                cumulative_delivered += d
            elif stop["location"] == "Warehouse" and stop.get("arrival") == return_time:
                stop["load"] = 0
            stop.pop("_job_id", None)

        num_orders_served = len([s for s in stops if s.get("node_index", 0) > 0])
        capacity_used_pct = (total_route_demand / vehicle_capacity * 100) if vehicle_capacity and num_orders_served else 0.0
        route_distance_km = (r.get("distance") or 0) / 1000.0 if isinstance(r.get("distance"), (int, float)) and r.get("distance") else 0.0
        if route_distance_km == 0 and len(stops) >= 2:
            dist_matrix = data.get("distance_matrix") or []
            for i in range(len(stops) - 1):
                a, b = stops[i]["node_index"], stops[i + 1]["node_index"]
                if a < len(dist_matrix) and b < len(dist_matrix[a]):
                    route_distance_km += dist_matrix[a][b] / 100.0
        route_time_h = (r.get("duration") or 0) / 3600.0 if isinstance(r.get("duration"), (int, float)) else 0.0
        if not route_time_h and len(steps) >= 2:
            route_time_h = (steps[-1].get("arrival", 0) - steps[0].get("arrival", 0)) / 3600.0
        total_distance += route_distance_km
        total_time += route_time_h

        routes.append({
            "vehicle_id": len(routes) + 1,
            "route": route_names,
            "distance": route_distance_km,
            "time": route_time_h,
            "load": total_route_demand,
            "capacity": vehicle_capacity,
            "capacity_used_pct": capacity_used_pct,
            "stops": stops,
            "return_time": return_time,
            "breaks": route_breaks,
        })

    return {
        "routes": routes,
        "total_distance": total_distance,
        "total_time": total_time,
        "orders_served": len(all_orders_served),
        "total_orders": len(data["orders"]),
        "all_orders_served": len(all_orders_served) == len(data["orders"]),
        "average_utilization": sum(r["capacity_used_pct"] for r in routes) / len(routes) if routes else 0,
    }
