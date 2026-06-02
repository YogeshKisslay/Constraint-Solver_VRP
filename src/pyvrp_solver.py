"""
PyVRP solver: build model from our data (from create_data_model), solve in-process, convert to same solution_data shape.

Uses precomputed OSRM matrices from create_data_model (same as OR-Tools/VROOM).
Constraints: capacity, time windows, working hours. Driver breaks: not supported in PyVRP v1 (documented).

Time windows: same flexible technique as OR-Tools — hard range = original ±20 min (clamped to working hours).
PyVRP has no soft-bound API, so only the expanded hard window is used; compliance is still reported against the original window.
"""

import os
from typing import Dict, List, Optional, Tuple

try:
    from pyvrp import Model
    from pyvrp.stop import MaxRuntime
    PYVRP_AVAILABLE = True
except ImportError:
    Model = None
    MaxRuntime = None
    PYVRP_AVAILABLE = False

# Default solve time limit (seconds); override with PYVRP_MAX_RUNTIME
DEFAULT_PYVRP_MAX_RUNTIME = 60

# Flexible time window: same as OR-Tools technique (±20 min hard range). PyVRP has no soft bounds API.
FLEX_TW_MINUTES = 20
FLEX_HUNDREDTHS = int(FLEX_TW_MINUTES / 60.0 * 100)


def _hundredths_to_seconds(hundredths: int) -> int:
    """Convert time from hundredths of hour to seconds."""
    return int(hundredths * 36)


def solve_pyvrp(data: Dict) -> Tuple[Optional[Dict], Optional[str]]:
    """
    Solve VRP using PyVRP (in-process). Uses same data dict from create_data_model.

    Returns (solution_data, None) on success or (None, error_message) on failure.
    solution_data has same shape as OR-Tools/VROOM (routes, stops, total_distance, etc.).
    Driver breaks: not supported by PyVRP in this integration; routes will have empty breaks.
    """
    if not PYVRP_AVAILABLE or Model is None:
        return None, "pyvrp not installed (pip install pyvrp)"

    try:
        n = len(data["locations"])
        num_vehicles = data["num_vehicles"]
        distance_matrix = data["distance_matrix"]
        time_matrix = data["time_matrix"]
        time_windows = data["time_windows"]
        service_times = data["service_times"]
        vehicle_capacities = data["vehicle_capacities"]
        vehicle_working_hours = data["vehicle_working_hours"]
        orders = data["orders"]
        demands = data["demands"]

        m = Model()

        # Depot (index 0)
        loc0 = data["locations"][0]
        x0, y0 = float(loc0[0]), float(loc0[1])
        depot = m.add_depot(x=x0, y=y0)

        # Flexible time window: hard range = original ±20 min (same as OR-Tools). Clamp to vehicle working hours.
        min_wh = min(vehicle_working_hours[v][0] for v in range(num_vehicles))
        max_wh = max(vehicle_working_hours[v][1] for v in range(num_vehicles))

        # Clients (indices 1..n-1)
        clients = []
        for i in range(1, n):
            loc = data["locations"][i]
            tw = time_windows[i]
            # Hard range: original window ±20 min, clamped to global working hours (PyVRP has no soft-bound API)
            flexible_start = max(min_wh, 0, tw[0] - FLEX_HUNDREDTHS)
            flexible_end = min(max_wh, tw[1] + FLEX_HUNDREDTHS)
            if flexible_end < flexible_start:
                flexible_end = flexible_start  # avoid invalid window
            tw_early_sec = _hundredths_to_seconds(flexible_start)
            tw_late_sec = _hundredths_to_seconds(flexible_end)
            svc_sec = _hundredths_to_seconds(service_times[i])
            delivery = abs(demands[i])
            c = m.add_client(
                x=float(loc[0]),
                y=float(loc[1]),
                delivery=delivery,
                service_duration=svc_sec,
                tw_early=tw_early_sec,
                tw_late=tw_late_sec,
            )
            clients.append(c)

        # Vehicle types: one per vehicle (heterogeneous capacity and working hours)
        for v_id in range(num_vehicles):
            cap = vehicle_capacities[v_id]
            wh = vehicle_working_hours[v_id]
            tw_early_sec = _hundredths_to_seconds(wh[0])
            tw_late_sec = _hundredths_to_seconds(wh[1])
            m.add_vehicle_type(
                num_available=1,
                capacity=cap,
                tw_early=tw_early_sec,
                tw_late=tw_late_sec,
            )

        # Edges: use our time and distance matrices (convert units)
        locations = m.locations
        for i in range(len(locations)):
            for j in range(len(locations)):
                if i == j:
                    continue
                dist_m = distance_matrix[i][j] * 10  # 0.01 km -> meters
                dur_sec = _hundredths_to_seconds(time_matrix[i][j])
                m.add_edge(locations[i], locations[j], distance=dist_m, duration=dur_sec)

        # Solve
        max_runtime = DEFAULT_PYVRP_MAX_RUNTIME
        try:
            t = os.environ.get("PYVRP_MAX_RUNTIME")
            if t is not None:
                max_runtime = int(t)
        except ValueError:
            pass
        res = m.solve(stop=MaxRuntime(max_runtime), display=False)

        # Get best solution
        best = getattr(res, "best", None)
        if best is None:
            best = getattr(res, "solution", res)
        if best is None:
            return None, "PyVRP returned no solution"

        # Extract routes: PyVRP solution has .routes (list or method that returns list)
        routes_attr = getattr(best, "routes", None)
        if routes_attr is None:
            return None, "PyVRP solution has no routes"
        if callable(routes_attr):
            routes_attr = routes_attr()

        # Build solution_data in same shape as OR-Tools/VROOM
        total_distance = 0.0
        total_time = 0.0
        all_orders_served = set()
        routes_out = []

        for vehicle_id, pyvrp_route in enumerate(routes_attr):
            # Visit sequence: depot -> clients -> depot. PyVRP route may list client indices.
            visits = getattr(pyvrp_route, "visits", None)
            if callable(visits):
                visit_list = list(visits())
            elif visits is not None and hasattr(visits, "__iter__") and not callable(visits):
                visit_list = list(visits)
            else:
                visit_list = []
            # PyVRP client indices: 0 = depot, 1..n-1 = clients in model.locations
            # Our node_index: 0 = depot, 1..n-1 = order index (1-based in stops = order index)
            stops = []
            route_names = []
            prev_node = 0
            route_dist_km = 0.0
            route_time_h = 0.0
            total_route_demand = 0
            cumulative_delivered = 0

            # Start at depot
            wh = vehicle_working_hours[vehicle_id]
            start_h = wh[0] / 100.0
            stops.append({
                "location": "Warehouse",
                "node_index": 0,
                "arrival": start_h,
                "departure": start_h,
                "load": 0,
            })
            route_names.append("Warehouse")

            current_time_h = start_h
            for visit in visit_list:
                # visit might be client index in PyVRP (1..n-1) or location object
                if hasattr(visit, "idx"):
                    node_index = visit.idx
                elif isinstance(visit, int):
                    node_index = visit
                else:
                    try:
                        node_index = locations.index(visit) if visit in locations else int(visit)
                    except (ValueError, TypeError):
                        continue
                if node_index == 0:
                    continue
                if node_index < 0 or node_index >= n:
                    continue

                # Travel from prev_node to node_index
                dist_km = distance_matrix[prev_node][node_index] / 100.0
                time_h = time_matrix[prev_node][node_index] / 100.0
                route_dist_km += dist_km
                route_time_h += time_h
                current_time_h += time_h

                arrival_h = current_time_h
                svc_h = service_times[node_index] / 100.0
                departure_h = arrival_h + svc_h
                current_time_h = departure_h

                demand_at = abs(demands[node_index])
                total_route_demand += demand_at
                order = orders[node_index - 1] if node_index <= len(orders) else None
                loc_name = f"Order {order['id']}" if order else f"Delivery {node_index}"
                remaining_load = total_route_demand - cumulative_delivered - demand_at
                cumulative_delivered += demand_at

                stops.append({
                    "location": loc_name,
                    "node_index": node_index,
                    "arrival": arrival_h,
                    "departure": departure_h,
                    "load": remaining_load,
                })
                route_names.append(loc_name)
                all_orders_served.add(node_index - 1)
                prev_node = node_index

            # Return to depot
            dist_km = distance_matrix[prev_node][0] / 100.0
            time_h = time_matrix[prev_node][0] / 100.0
            route_dist_km += dist_km
            route_time_h += time_h
            return_time = current_time_h + time_h
            stops.append({
                "location": "Warehouse",
                "node_index": 0,
                "arrival": return_time,
                "departure": return_time,
                "load": 0,
            })
            route_names.append("Warehouse")
            if stops:
                stops[0]["load"] = total_route_demand

            cap = vehicle_capacities[vehicle_id] if vehicle_id < len(vehicle_capacities) else 1
            capacity_used_pct = (total_route_demand / cap * 100) if cap else 0.0

            total_distance += route_dist_km
            total_time += route_time_h

            routes_out.append({
                "vehicle_id": vehicle_id + 1,
                "route": route_names,
                "distance": route_dist_km,
                "time": route_time_h,
                "load": total_route_demand,
                "capacity": cap,
                "capacity_used_pct": capacity_used_pct,
                "stops": stops,
                "return_time": return_time,
                "breaks": [],
            })

        # Empty routes for unused vehicles
        for vehicle_id in range(len(routes_out), num_vehicles):
            cap = vehicle_capacities[vehicle_id] if vehicle_id < len(vehicle_capacities) else 150
            routes_out.append({
                "vehicle_id": vehicle_id + 1,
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

        return {
            "routes": routes_out,
            "total_distance": total_distance,
            "total_time": total_time,
            "orders_served": len(all_orders_served),
            "total_orders": len(orders),
            "all_orders_served": len(all_orders_served) == len(orders),
            "average_utilization": sum(r["capacity_used_pct"] for r in routes_out) / len(routes_out) if routes_out else 0.0,
        }, None

    except Exception as e:
        return None, str(e)
