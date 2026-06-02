"""
VRP Solver using OR-Tools

Uses OSRM for real road distances and travel times (no Euclidean, no hardcoded speed).
Constraints: capacity, time windows, working hours.
"""

from ortools.constraint_solver import routing_enums_pb2
from ortools.constraint_solver import pywrapcp

from osrm_client import get_osrm_time_distance_matrix


def create_data_model(warehouse, orders, vehicles, osrm_base_url=None, use_osrm_cache=True):
    """
    Create the data model for OR-Tools using OSRM for distance and time matrices.

    Args:
        warehouse: dict with "location" = (latitude, longitude)
        orders: list of dicts with "location" = (lat, lon), "demand", "time_window", "service_time"
        vehicles: list of dicts with "capacity", "working_hours" = (start, end)
        osrm_base_url: OSRM server base (default from OSRM_BASE_URL or http://localhost:5000)
        use_osrm_cache: use local cache for OSRM responses

    Returns:
        Dictionary containing all problem data. distance_matrix in 0.01 km, time_matrix in 0.01 h.
    """
    locations = [warehouse["location"]] + [order["location"] for order in orders]
    num_locations = len(locations)
    num_vehicles = len(vehicles)

    # OSRM: get distance (meters) and time (seconds) matrices
    dist_meters, time_seconds = get_osrm_time_distance_matrix(
        locations,
        base_url=osrm_base_url or "http://localhost:5000",
        batch_size=100,
        use_cache=use_osrm_cache,
    )

    # Convert to solver units: distance in 0.01 km, time in 0.01 h (hundredths)
    # meters -> 0.01 km: int(m / 10)
    # seconds -> 0.01 h: int(s / 36)
    distance_matrix = [[int(dist_meters[i][j] / 10) for j in range(num_locations)] for i in range(num_locations)]
    time_matrix = [[int(time_seconds[i][j] / 36) for j in range(num_locations)] for i in range(num_locations)]

    for i in range(num_locations):
        distance_matrix[i][i] = 0
        time_matrix[i][i] = 0

    demands = [0] + [order["demand"] for order in orders]
    vehicle_capacities = [v["capacity"] for v in vehicles]

    min_start = min(v["working_hours"][0] for v in vehicles)
    max_end = max(v["working_hours"][1] for v in vehicles)
    time_windows = [(int(min_start * 100), int(max_end * 100))]
    for order in orders:
        tw_start = int(order["time_window"][0] * 100)
        tw_end = int(order["time_window"][1] * 100)
        time_windows.append((tw_start, tw_end))

    service_times = [0] + [int(order["service_time"] * 100) for order in orders]
    vehicle_working_hours = [
        (int(v["working_hours"][0] * 100), int(v["working_hours"][1] * 100))
        for v in vehicles
    ]
    vehicle_break_after_hundredths = []
    vehicle_break_duration_hundredths = []
    for v in vehicles:
        after = v.get("break_after_hours")
        dur_min = v.get("break_duration_minutes")
        vehicle_break_after_hundredths.append(int(after * 100) if after is not None else None)
        vehicle_break_duration_hundredths.append(int(dur_min / 60.0 * 100) if dur_min is not None else None)

    pickup_delivery_pairs = {}
    for idx, order in enumerate(orders, start=1):
        if order.get("type") == "pickup" and order.get("pair_id"):
            pair_id = order["pair_id"]
            if pair_id not in pickup_delivery_pairs:
                pickup_delivery_pairs[pair_id] = {}
            pickup_delivery_pairs[pair_id]["pickup"] = idx
        elif order.get("type") == "delivery" and order.get("pair_id"):
            pair_id = order["pair_id"]
            if pair_id not in pickup_delivery_pairs:
                pickup_delivery_pairs[pair_id] = {}
            pickup_delivery_pairs[pair_id]["delivery"] = idx

    data = {
        "distance_matrix": distance_matrix,
        "time_matrix": time_matrix,
        "demands": demands,
        "vehicle_capacities": vehicle_capacities,
        "num_vehicles": num_vehicles,
        "depot": 0,
        "time_windows": time_windows,
        "service_times": service_times,
        "vehicle_working_hours": vehicle_working_hours,
        "vehicle_break_after_hundredths": vehicle_break_after_hundredths,
        "vehicle_break_duration_hundredths": vehicle_break_duration_hundredths,
        "locations": locations,
        "warehouse": warehouse,
        "orders": orders,
        "vehicles": vehicles,
        "pickup_delivery_pairs": pickup_delivery_pairs,
    }
    return data


def create_routing_model(data, allow_partial_solution=False, tw_compliance_technique=None):
    """
    Create and configure the OR-Tools routing model.

    tw_compliance_technique: optional "1", "2", "3", "12", or "13" for time window compliance.
      - "1": High soft penalty only (100M)
      - "2": Negative fixed cost per vehicle only (-5000)
      - "3": Max 21 stops per vehicle + tight flexible window (±20 min)
      - "12": Tech 1 + Tech 2 together
      - "13": Tech 1 + Tech 3 together (high penalty + max 21 stops per vehicle)
      - None or "": baseline
    """
    tw_tech = (tw_compliance_technique or "").strip()
    manager = pywrapcp.RoutingIndexManager(
        len(data["distance_matrix"]),
        data["num_vehicles"],
        data["depot"]
    )
    routing = pywrapcp.RoutingModel(manager)

    def distance_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        return data["distance_matrix"][from_node][to_node]

    transit_callback_index = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

    # Technique 2 (or 12): negative fixed cost to encourage using more vehicles
    if tw_tech in ("2", "12"):
        for vehicle_id in range(data["num_vehicles"]):
            routing.SetFixedCostOfVehicle(-5000, vehicle_id)

    def demand_callback(from_index):
        from_node = manager.IndexToNode(from_index)
        return data["demands"][from_node]

    demand_callback_index = routing.RegisterUnaryTransitCallback(demand_callback)
    has_pickup_delivery = bool(data.get("pickup_delivery_pairs"))

    if has_pickup_delivery:
        max_capacity = max(data["vehicle_capacities"])
        max_possible_load = sum(max(0, d) for d in data["demands"])
        dimension_max = max(max_capacity, max_possible_load)
        routing.AddDimension(
            demand_callback_index, -dimension_max, dimension_max, False, "Capacity"
        )
        capacity_dimension = routing.GetDimensionOrDie("Capacity")
        for vehicle_id in range(data["num_vehicles"]):
            vehicle_capacity = data["vehicle_capacities"][vehicle_id]
            capacity_dimension.CumulVar(routing.Start(vehicle_id)).SetRange(0, vehicle_capacity)
            capacity_dimension.CumulVar(routing.End(vehicle_id)).SetRange(0, vehicle_capacity)
    else:
        all_deliveries = all(d <= 0 for d in data["demands"])
        if all_deliveries:
            max_capacity = max(data["vehicle_capacities"])
            routing.AddDimension(
                demand_callback_index, 0, max_capacity, False, "Capacity"
            )
            capacity_dimension = routing.GetDimensionOrDie("Capacity")
            for vehicle_id in range(data["num_vehicles"]):
                vehicle_capacity = data["vehicle_capacities"][vehicle_id]
                capacity_dimension.CumulVar(routing.Start(vehicle_id)).SetRange(vehicle_capacity, vehicle_capacity)
                capacity_dimension.CumulVar(routing.End(vehicle_id)).SetRange(0, vehicle_capacity)
        else:
            routing.AddDimensionWithVehicleCapacity(
                demand_callback_index, 0, data["vehicle_capacities"], True, "Capacity"
            )

    # Technique 3 (or 13): cap max stops per vehicle to spread work
    if tw_tech in ("3", "13"):
        max_stops_per_vehicle = 21  # 20 was infeasible with tight flexible window
        def stops_callback(from_index, to_index):
            to_node = manager.IndexToNode(to_index)
            return 1 if to_node != data["depot"] else 0
        stops_callback_index = routing.RegisterTransitCallback(stops_callback)
        routing.AddDimension(stops_callback_index, 0, max_stops_per_vehicle, True, "Stops")

    # Time: travel_time (hundredths of h) + service_time (hundredths of h)
    def time_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        travel = data["time_matrix"][from_node][to_node]
        service = data["service_times"][from_node]
        return travel + service

    time_callback_index = routing.RegisterTransitCallback(time_callback)
    # time_windows are in hundredths; vehicle working_hours in data["vehicles"] are decimal hours
    max_tw_end = max(tw[1] for tw in data["time_windows"])
    max_wh_end = max(int(v["working_hours"][1] * 100) for v in data["vehicles"])
    max_time_capacity = max(max_tw_end, max_wh_end) + 2400
    routing.AddDimension(
        time_callback_index, max_time_capacity, max_time_capacity, False, "Time"
    )
    time_dimension = routing.GetDimensionOrDie("Time")

    for location_idx, time_window in enumerate(data["time_windows"]):
        index = manager.NodeToIndex(location_idx)
        if location_idx == 0:
            if time_window[0] < time_window[1]:
                time_dimension.CumulVar(index).SetRange(time_window[0], time_window[1])
        else:
            tw_start, tw_end = time_window
            if tw_start < tw_end:
                # Tighter flexible window: ±20 min (in hundredths of hour) to help TW compliance
                flex_minutes = 20
                flex_hundredths = int(flex_minutes / 60.0 * 100)
                flexible_start = max(0, tw_start - flex_hundredths)
                flexible_end = min(max_time_capacity, tw_end + flex_hundredths)
                min_wh = int(min(v["working_hours"][0] for v in data["vehicles"]) * 100)
                max_wh = int(max(v["working_hours"][1] for v in data["vehicles"]) * 100)
                flexible_start = max(min_wh, flexible_start)
                flexible_end = min(max_wh, flexible_end)
                time_dimension.CumulVar(index).SetRange(flexible_start, flexible_end)
                # Technique 1, 12, 13 only: high penalty for TW; Tech 3 uses tight window + max stops
                penalty = 100000000 if tw_tech in ("1", "12", "13") else 1000000
                if tw_start > flexible_start:
                    time_dimension.SetCumulVarSoftLowerBound(index, tw_start, penalty)
                if tw_end < flexible_end:
                    time_dimension.SetCumulVarSoftUpperBound(index, tw_end, penalty)

    for vehicle_id in range(data["num_vehicles"]):
        start_time, end_time = data["vehicle_working_hours"][vehicle_id]
        time_dimension.CumulVar(routing.Start(vehicle_id)).SetMin(start_time)
        time_dimension.CumulVar(routing.End(vehicle_id)).SetMax(end_time)

    break_interval_vars = []
    break_after = data.get("vehicle_break_after_hundredths") or [None] * data["num_vehicles"]
    break_dur = data.get("vehicle_break_duration_hundredths") or [None] * data["num_vehicles"]
    solver = routing.solver()
    for vehicle_id in range(data["num_vehicles"]):
        start_time, end_time = data["vehicle_working_hours"][vehicle_id]
        after_h = break_after[vehicle_id] if vehicle_id < len(break_after) else None
        dur_h = break_dur[vehicle_id] if vehicle_id < len(break_dur) else None
        if after_h is not None and dur_h is not None and dur_h > 0:
            # Break window: can start between (departure + break_after) and (shift_end - duration).
            # Use shift_start as interval lower bound; constraint below enforces "after departure".
            start_min = start_time
            start_max = end_time - dur_h
            if start_max > start_min:
                biv = solver.FixedDurationIntervalVar(start_min, start_max, dur_h, False, "break")
                node_visit_transits = [0] * routing.Size()
                time_dimension.SetBreakIntervalsOfVehicle([biv], vehicle_id, node_visit_transits)
                # Break must start at least break_after (e.g. 4.5h) after departure from warehouse.
                departure_cumul = time_dimension.CumulVar(routing.Start(vehicle_id))
                solver.Add(biv.StartExpr() >= departure_cumul + after_h)
                # Break must end before return to warehouse (break during route, not after return).
                return_cumul = time_dimension.CumulVar(routing.End(vehicle_id))
                solver.Add(biv.EndExpr() <= return_cumul)
                break_interval_vars.append(biv)
            else:
                break_interval_vars.append(None)
        else:
            break_interval_vars.append(None)
    data["_break_interval_vars"] = break_interval_vars

    if data.get("pickup_delivery_pairs"):
        for pair_id, pair_nodes in data["pickup_delivery_pairs"].items():
            if "pickup" in pair_nodes and "delivery" in pair_nodes:
                routing.AddPickupAndDelivery(
                    manager.NodeToIndex(pair_nodes["pickup"]),
                    manager.NodeToIndex(pair_nodes["delivery"]),
                )

    search_parameters = pywrapcp.DefaultRoutingSearchParameters()
    num_nodes = len(data["distance_matrix"])
    if num_nodes > 500:
        search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        search_parameters.time_limit.seconds = 1200
        search_parameters.solution_limit = 5
    elif num_nodes > 200:
        search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
        search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        search_parameters.time_limit.seconds = 120
    else:
        search_parameters.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
        search_parameters.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        search_parameters.time_limit.seconds = 30

    return routing, manager, search_parameters


def solve_vrp(data, routing, manager, search_parameters):
    """Solve the VRP."""
    import time
    print("      Starting solver...")
    start_time = time.time()
    if len(data["distance_matrix"]) > 200:
        print("      This may take a few minutes for large problems...")
    solution = routing.SolveWithParameters(search_parameters)
    if len(data["distance_matrix"]) > 200:
        print(f"      Solver completed in {time.time() - start_time:.1f} seconds")
    return solution


def extract_solution(data, routing, manager, solution):
    """Extract solution from OR-Tools."""
    if not solution:
        return None
    time_dimension = routing.GetDimensionOrDie("Time")
    capacity_dimension = routing.GetDimensionOrDie("Capacity")
    total_distance = 0
    total_time = 0
    routes = []
    all_orders_served = set()
    all_deliveries = all(d <= 0 for d in data["demands"])

    for vehicle_id in range(data["num_vehicles"]):
        index = routing.Start(vehicle_id)
        route = []
        route_distance = 0
        route_time = 0
        stops = []
        start_index = routing.Start(vehicle_id)
        initial_load = solution.Value(capacity_dimension.CumulVar(start_index))
        current_load = initial_load
        max_load = current_load
        # Precompute end cumul and total route demand for display
        walk_index = index
        while not routing.IsEnd(walk_index):
            walk_index = solution.Value(routing.NextVar(walk_index))
        end_cumul = solution.Value(capacity_dimension.CumulVar(walk_index))
        total_route_demand = initial_load - end_cumul  # sum of demands delivered on this route
        cumulative_delivered = 0  # for delivery: show remaining = total_route_demand - cumulative

        while not routing.IsEnd(index):
            node_index = manager.IndexToNode(index)
            arrival_time = solution.Value(time_dimension.CumulVar(index)) / 100.0
            departure_time = arrival_time + data["service_times"][node_index] / 100.0
            if node_index == 0:
                location_name = "Warehouse"
            else:
                order = data["orders"][node_index - 1]
                location_name = f"Delivery {order['id']}" if order.get("type") == "delivery" else f"Order {order['id']}"
                all_orders_served.add(node_index - 1)
            route.append(location_name)
            cumul_at_node = solution.Value(capacity_dimension.CumulVar(index))
            next_index = solution.Value(routing.NextVar(index))
            # Delivery: show remaining load = total_route_demand minus demand delivered so far (starts at total, ends at 0).
            if all_deliveries:
                if node_index == 0:
                    display_load = total_route_demand
                else:
                    demand_at_stop = abs(data["demands"][node_index])
                    display_load = total_route_demand - cumulative_delivered - demand_at_stop  # remaining after this delivery
                    cumulative_delivered += demand_at_stop
            else:
                display_load = cumul_at_node + data["demands"][node_index] if node_index > 0 else cumul_at_node
            max_load = max(max_load, display_load)
            stops.append({
                "location": location_name,
                "node_index": node_index,
                "arrival": arrival_time,
                "departure": departure_time,
                "load": display_load,
            })
            current_load = display_load
            previous_index = index
            index = next_index
            route_distance += data["distance_matrix"][manager.IndexToNode(previous_index)][manager.IndexToNode(index)]
            route_time += data["time_matrix"][manager.IndexToNode(previous_index)][manager.IndexToNode(index)]

        return_time = solution.Value(time_dimension.CumulVar(index)) / 100.0
        end_cumul = solution.Value(capacity_dimension.CumulVar(index))  # actual remaining load when arriving at depot (already computed above)
        end_load = 0 if all_deliveries else end_cumul  # display 0 (empty) at return for delivery
        route.append("Warehouse")
        stops.append({"location": "Warehouse", "node_index": 0, "arrival": return_time, "departure": return_time, "load": end_load})
        # Display: at first stop (leaving warehouse) show total load carried = sum of demands for this route
        if stops:
            stops[0]["load"] = total_route_demand
        route_distance_km = route_distance / 100.0
        route_time_hours = route_time / 100.0
        total_distance += route_distance_km
        total_time += route_time_hours
        vehicle_capacity = data["vehicle_capacities"][vehicle_id]
        num_orders_served = len([s for s in stops if s["node_index"] > 0])
        if all_deliveries and num_orders_served:
            capacity_used_pct = total_route_demand / vehicle_capacity * 100 if vehicle_capacity else 0.0
        else:
            capacity_used_pct = (initial_load - current_load) / vehicle_capacity * 100 if vehicle_capacity and num_orders_served else 0.0
        route_breaks = []
        break_vars = data.get("_break_interval_vars") or []
        if vehicle_id < len(break_vars) and break_vars[vehicle_id] is not None:
            biv = break_vars[vehicle_id]
            start_h, end_h = None, None
            try:
                start_hundredths = solution.Value(biv.StartExpr())
                end_hundredths = solution.Value(biv.EndExpr())
                start_h = start_hundredths / 100.0
                end_h = end_hundredths / 100.0
            except Exception:
                pass
            # Fallback: if solver didn't assign break (0/0 or invalid), place break in first gap after (departure + break_after)
            if start_h is None or end_h is None or (start_h == 0 and end_h == 0) or end_h <= start_h:
                v = data.get("vehicles")
                if v and vehicle_id < len(v):
                    wh = v[vehicle_id].get("working_hours")
                    after = v[vehicle_id].get("break_after_hours")
                    dur_min = v[vehicle_id].get("break_duration_minutes")
                    if wh and after is not None and dur_min is not None and dur_min > 0 and stops:
                        break_dur_h = dur_min / 60.0
                        # Break at least break_after after departure from warehouse (first stop departure)
                        departure_h = stops[0].get("departure")
                        min_break_start = (departure_h + after) if departure_h is not None else (wh[0] + after)
                        # Find first gap in route after min_break_start that fits the break (no overlap with stops)
                        busy = [(s["arrival"], s["departure"]) for s in stops]
                        busy.sort(key=lambda x: x[0])
                        # Merge overlapping intervals
                        merged = []
                        for a, b in busy:
                            if merged and a <= merged[-1][1]:
                                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                            else:
                                merged.append((a, b))
                        # First gap after min_break_start with length >= break_dur_h
                        gap_start = min_break_start
                        for a, b in merged:
                            if gap_start + break_dur_h <= a:
                                start_h = gap_start
                                end_h = start_h + break_dur_h
                                break
                            gap_start = max(gap_start, b)
                        else:
                            if gap_start + break_dur_h <= wh[1]:
                                start_h = gap_start
                                end_h = start_h + break_dur_h
            # Only add break if it ends before return to warehouse (break during route, not after return).
            if start_h is not None and end_h is not None and end_h > start_h and end_h <= return_time:
                route_breaks.append({"start": start_h, "end": end_h, "duration_minutes": round((end_h - start_h) * 60)})
        routes.append({
            "vehicle_id": vehicle_id + 1,
            "route": route,
            "distance": route_distance_km,
            "time": route_time_hours,
            "load": max_load,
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
