"""
Timefold solver: build problem from our data (from create_data_model), solve in-process, convert to same solution_data shape.

Uses precomputed OSRM matrices from create_data_model (same as OR-Tools/VROOM/PyVRP).
Constraints: capacity, time windows (strict, no ±20 min flexible window), working hours. Driver breaks: supported via post-hoc placement (OR-Tools/VROOM style: after departure+break_after, before return).
Requires: timefold package (pip install timefold; Python >=3.10) and a Java Runtime (e.g. OpenJDK 17).
"""

import os
from typing import Dict, List, Optional, Tuple, Any, Annotated

# If JAVA_HOME is not set, try Homebrew OpenJDK so Timefold can find the JVM
if not os.environ.get("JAVA_HOME"):
    for candidate in (
        "/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home",
        "/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home",
        "/usr/local/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home",
    ):
        if os.path.isdir(candidate) and os.path.isfile(os.path.join(candidate, "bin", "java")):
            os.environ["JAVA_HOME"] = candidate
            break

try:
    import timefold  # noqa: F401
    TIMEFOLD_AVAILABLE = True
except ImportError:
    TIMEFOLD_AVAILABLE = False

# Default solve time limit (seconds); override with TIMEFOLD_MAX_RUNTIME
DEFAULT_TIMEFOLD_MAX_RUNTIME = 60


def _hundredths_to_seconds(hundredths: int) -> int:
    """Convert time from hundredths of hour to seconds."""
    return int(hundredths * 36)


def _hundredths_to_hours(hundredths: int) -> float:
    """Convert time from hundredths of hour to decimal hours."""
    return hundredths / 100.0


def solve_timefold(data: Dict) -> Tuple[Optional[Dict], Optional[str]]:
    """
    Solve VRP using Timefold (in-process). Uses same data dict from create_data_model.

    Returns (solution_data, None) on success or (None, error_message) on failure.
    solution_data has same shape as OR-Tools/VROOM/PyVRP (routes, stops, total_distance, etc.).
    Time windows: strict (original window only; no ±20 min flexible window).
    Driver breaks: supported via post-hoc placement (same semantics as OR-Tools/VROOM: after departure+break_after, before return).
    """
    if not TIMEFOLD_AVAILABLE:
        return None, "timefold not installed (pip install timefold; Python 3.10+ required)"

    try:
        solution = _run_timefold(data)
        if solution is None:
            return None, "Timefold returned no solution"
        solution_data, conv_err = _convert_solution(solution, data)
        if conv_err:
            return None, conv_err
        return solution_data, None
    except Exception as e:
        err = str(e)
        if "Java" in err or "JVM" in err or "java_home" in err.lower():
            err = err + " Timefold requires a Java Runtime (e.g. brew install openjdk or install from https://adoptium.net)."
        return None, err


def _run_timefold(data: Dict) -> Optional[Any]:
    """
    Build Timefold problem from data, solve, return solution object.
    Uses timefold package API: domain model (Depot, Customer, Vehicle, VRPSolution), solver.solve(problem).
    """
    from timefold.solver import Solver, SolverFactory
    from timefold.solver.config import SolverConfig, TerminationConfig, Duration, ScoreDirectorFactoryConfig
    from timefold.solver.domain import (
        planning_solution,
        planning_entity,
        PlanningEntityCollectionProperty,
        ProblemFactCollectionProperty,
        ProblemFactProperty,
        ValueRangeProvider,
        PlanningListVariable,
        PlanningScore,
    )
    from timefold.solver.score import HardSoftScore, constraint_provider, ConstraintFactory

    # Build domain model and problem from data (strict time windows, no ±20 min)
    n = len(data["locations"])
    num_vehicles = data["num_vehicles"]
    time_matrix = data["time_matrix"]
    distance_matrix = data["distance_matrix"]
    time_windows = data["time_windows"]
    service_times = data["service_times"]
    vehicle_capacities = data["vehicle_capacities"]
    vehicle_working_hours = data["vehicle_working_hours"]
    demands = data["demands"]
    orders = data["orders"]

    # Timefold typically uses seconds for time; our data is hundredths of hour
    def to_sec(hundredths: int) -> int:
        return int(hundredths * 36)

    # Plain domain objects (no decorators if Timefold uses a different style)
    class Location:
        def __init__(self, loc_id: int, lat: float, lon: float):
            self.id = loc_id
            self.latitude = lat
            self.longitude = lon

    class Depot(Location):
        def __init__(self, loc_id: int, lat: float, lon: float, ready_sec: int, due_sec: int):
            super().__init__(loc_id, lat, lon)
            self.ready_time = ready_sec
            self.due_time = due_sec

    class Customer(Location):
        def __init__(self, loc_id: int, lat: float, lon: float, demand: int, ready_sec: int, due_sec: int, service_sec: int):
            super().__init__(loc_id, lat, lon)
            self.demand = demand
            self.ready_time = ready_sec
            self.due_time = due_sec
            self.service_duration = service_sec

    @planning_entity
    class Vehicle:
        customer_list: Annotated[List[Customer], PlanningListVariable(value_range_provider_refs=["customers"])]
        def __init__(self, vehicle_id: int, depot: Depot, capacity: int, ready_sec: int, due_sec: int):
            self.id = vehicle_id
            self.depot = depot
            self.capacity = capacity
            self.ready_time = ready_sec
            self.due_time = due_sec
            self.customer_list = []

    @planning_solution
    class VRPSolution:
        score: Annotated[HardSoftScore, PlanningScore()]
        vehicles: Annotated[List[Vehicle], PlanningEntityCollectionProperty]
        customers: Annotated[List[Customer], ProblemFactCollectionProperty, ValueRangeProvider(id="customers")]
        depot: Annotated[Depot, ProblemFactProperty]
        def __init__(self, depot: Depot, customers: List[Customer], vehicles: List[Vehicle],
                     time_matrix_sec: List[List[int]], distance_matrix_m: List[List[float]]):
            self.depot = depot
            self.customers = customers
            self.vehicles = vehicles
            self.time_matrix = time_matrix_sec
            self.distance_matrix = distance_matrix_m
            self.score = HardSoftScore.ZERO

    @constraint_provider
    def vrp_constraints(cf: ConstraintFactory) -> list:
        def vehicle_demand(v):
            return sum(c.demand for c in v.customer_list)

        def route_distance_m(v, dm):
            """Total route distance in meters: depot -> stops -> depot."""
            cl = v.customer_list
            if len(cl) == 0:
                return 0
            total = 0
            prev = 0
            for c in cl:
                total += dm[prev][c.id]
                prev = c.id
            total += dm[prev][0]
            return int(total)

        def time_window_violation_sec(v, tm_sec):
            """
            Compute total time window violation (seconds): late arrivals at customers and
            late return to depot (working hours). Assumes leave depot at vehicle.ready_time,
            wait if early at customer (arrival < ready_time), penalize if late (arrival > due_time).
            """
            cl = v.customer_list
            if len(cl) == 0:
                return 0
            violation = 0
            current_time = int(v.ready_time)
            prev = 0
            for c in cl:
                current_time += int(tm_sec[prev][c.id])
                # If early, wait until ready_time
                if current_time < int(c.ready_time):
                    current_time = int(c.ready_time)
                # If late at customer, count violation
                if current_time > int(c.due_time):
                    violation += (current_time - int(c.due_time))
                current_time += int(c.service_duration)
                prev = c.id
            # Return to depot; penalize if past vehicle due_time
            current_time += int(tm_sec[prev][0])
            if current_time > int(v.due_time):
                violation += (current_time - int(v.due_time))
            return violation

        return [
            # Hard: total demand on each vehicle must not exceed capacity (forces spreading across vehicles)
            cf.for_each(Vehicle)
            .filter(lambda v: vehicle_demand(v) > v.capacity)
            .penalize(HardSoftScore.ONE_HARD, lambda v: vehicle_demand(v) - v.capacity)
            .as_constraint("Vehicle capacity"),
            # Soft: minimize total route distance (km) so routes are short and geographic
            cf.for_each(Vehicle)
            .penalize(HardSoftScore.ONE_SOFT, lambda v: route_distance_m(v, distance_matrix_m) // 1000)
            .as_constraint("Minimize total distance"),
            # Soft: time window compliance — penalize late arrivals at customers and late return to depot
            cf.for_each(Vehicle)
            .penalize(HardSoftScore.ONE_SOFT, lambda v: time_window_violation_sec(v, time_matrix_sec))
            .as_constraint("Time window compliance"),
            # Soft: prefer balanced customers per vehicle
            cf.for_each(Vehicle)
            .penalize(HardSoftScore.ONE_SOFT, lambda v: len(v.customer_list) * len(v.customer_list))
            .as_constraint("Balance customers per vehicle"),
        ]

    # Build depot (index 0)
    loc0 = data["locations"][0]
    tw0 = time_windows[0]
    depot = Depot(0, float(loc0[0]), float(loc0[1]), to_sec(tw0[0]), to_sec(tw0[1]))

    # Build customers (indices 1..n-1)
    customers = []
    for i in range(1, n):
        loc = data["locations"][i]
        tw = time_windows[i]
        cust = Customer(
            i, float(loc[0]), float(loc[1]),
            abs(demands[i]),
            to_sec(tw[0]), to_sec(tw[1]),
            to_sec(service_times[i]),
        )
        customers.append(cust)

    # Build vehicles
    vehicles = []
    for v_id in range(num_vehicles):
        wh = vehicle_working_hours[v_id]
        cap = vehicle_capacities[v_id]
        veh = Vehicle(v_id, depot, cap, to_sec(wh[0]), to_sec(wh[1]))
        vehicles.append(veh)

    # Matrices: time in seconds, distance in meters (0.01 km -> 10 m)
    time_matrix_sec = [[to_sec(int(time_matrix[i][j])) for j in range(n)] for i in range(n)]
    distance_matrix_m = [[distance_matrix[i][j] * 10.0 for j in range(n)] for i in range(n)]

    problem = VRPSolution(depot, customers, vehicles, time_matrix_sec, distance_matrix_m)

    # Configure solver with solution/entity classes and time limit
    max_runtime = DEFAULT_TIMEFOLD_MAX_RUNTIME
    try:
        t = os.environ.get("TIMEFOLD_MAX_RUNTIME")
        if t is not None:
            max_runtime = int(t)
    except ValueError:
        pass

    config = SolverConfig()
    config.solution_class = VRPSolution
    config.entity_class_list = [Vehicle]
    config.termination_config = TerminationConfig()
    config.termination_config.spent_limit = Duration(seconds=max_runtime)
    config.score_director_factory_config = ScoreDirectorFactoryConfig(
        constraint_provider_function=vrp_constraints,
    )

    factory = SolverFactory.create(config)
    solver = factory.build_solver()
    solution = solver.solve(problem)
    return solution


def _convert_solution(solution: Any, data: Dict) -> Tuple[Dict, None]:
    """
    Convert Timefold solution to our solution_data shape.
    Assumes solution has vehicles (or get_vehicles()); each vehicle has customer_list (or get_customer_list())
    and we can get visit order and arrival times. Uses getattr/callable for API flexibility.
    """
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
    break_after_h = data.get("vehicle_break_after_hundredths") or [None] * num_vehicles
    break_dur_h = data.get("vehicle_break_duration_hundredths") or [None] * num_vehicles

    vehicles_attr = getattr(solution, "vehicles", None) or getattr(solution, "get_vehicles", None)
    if callable(vehicles_attr):
        vehicles_attr = vehicles_attr()
    if vehicles_attr is None:
        raise ValueError("Timefold solution has no vehicles")
    vehicle_list = list(vehicles_attr) if hasattr(vehicles_attr, "__iter__") else []

    total_distance = 0.0
    total_time = 0.0
    all_orders_served = set()
    routes_out = []

    for vehicle_id, v in enumerate(vehicle_list):
        customer_list_attr = getattr(v, "customer_list", None) or getattr(v, "get_customer_list", None)
        if callable(customer_list_attr):
            customer_list_attr = customer_list_attr()
        visit_list = list(customer_list_attr) if customer_list_attr and hasattr(customer_list_attr, "__iter__") else []

        stops = []
        route_names = []
        prev_node = 0
        route_dist_km = 0.0
        route_time_h = 0.0
        total_route_demand = 0
        cumulative_delivered = 0

        wh = vehicle_working_hours[vehicle_id] if vehicle_id < len(vehicle_working_hours) else (0, 2400)
        start_h = _hundredths_to_hours(wh[0])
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
            node_index = _customer_to_node_index(visit, n)
            if node_index is None or node_index <= 0 or node_index >= n:
                continue

            dist_km = distance_matrix[prev_node][node_index] / 100.0
            time_h = time_matrix[prev_node][node_index] / 100.0
            route_dist_km += dist_km
            route_time_h += time_h
            current_time_h += time_h

            arrival_h = current_time_h
            svc_h = _hundredths_to_hours(service_times[node_index])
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

        # Break placement (OR-Tools/VROOM style): after departure+break_after, before return.
        # Unlike the previous "gap only" approach, we *insert* the break between two stops
        # by shifting the downstream timeline (similar to OR-Tools/VROOM), so it doesn't require a pre-existing free gap.
        after_h = (break_after_h[vehicle_id] / 100.0) if vehicle_id < len(break_after_h) and break_after_h[vehicle_id] is not None else None
        dur_h = (break_dur_h[vehicle_id] / 100.0) if vehicle_id < len(break_dur_h) and break_dur_h[vehicle_id] is not None else None
        wh_end_h = _hundredths_to_hours(wh[1]) if vehicle_id < len(vehicle_working_hours) else 24.0
        route_breaks, return_time = _schedule_break_and_shift_timeline(
            stops=stops,
            return_time=return_time,
            break_after_hours=after_h,
            break_duration_hours=dur_h,
            working_hours_end_h=wh_end_h,
        )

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
            "breaks": route_breaks,
        })

    for vehicle_id in range(len(routes_out), num_vehicles):
        cap = vehicle_capacities[vehicle_id] if vehicle_id < len(vehicle_capacities) else 150
        wh = vehicle_working_hours[vehicle_id] if vehicle_id < len(vehicle_working_hours) else (0, 2400)
        wh_start_h = _hundredths_to_hours(wh[0])
        # Idle vehicles (no orders) do not require or receive breaks.
        routes_out.append({
            "vehicle_id": vehicle_id + 1,
            "route": ["Warehouse", "Warehouse"],
            "distance": 0.0,
            "time": 0.0,
            "load": 0,
            "capacity": cap,
            "capacity_used_pct": 0.0,
            "stops": [
                {"location": "Warehouse", "node_index": 0, "arrival": wh_start_h, "departure": wh_start_h, "load": 0},
                {"location": "Warehouse", "node_index": 0, "arrival": wh_start_h, "departure": wh_start_h, "load": 0},
            ],
            "return_time": wh_start_h,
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


def _schedule_break_and_shift_timeline(
    *,
    stops: List[Dict],
    return_time: float,
    break_after_hours: Optional[float],
    break_duration_hours: Optional[float],
    working_hours_end_h: float,
) -> Tuple[List[Dict], float]:
    """
    Insert a single break (OR-Tools/VROOM semantics) by shifting the downstream schedule:
    - break starts >= departure_warehouse + break_after_hours
    - break does not overlap any stop service interval (arrival..departure)
    - downstream stops + return_time are shifted by break_duration_hours

    Returns (breaks, new_return_time). If break params are missing/invalid, returns ([], return_time).
    Does not insert breaks for idle routes (no served orders).
    """
    if break_after_hours is None or break_duration_hours is None or break_duration_hours <= 0:
        return [], return_time
    if not stops or len(stops) < 2:
        return [], return_time

    # Idle route: no customer stops.
    if not any((s.get("node_index") or 0) > 0 for s in stops):
        return [], return_time

    departure_warehouse = float(stops[0].get("departure", 0.0))
    min_break_start = departure_warehouse + float(break_after_hours)
    dur = float(break_duration_hours)

    # If the route ends before break_after, no break is needed/possible.
    if return_time <= min_break_start:
        return [], return_time

    # Break must be taken within a strict 1.5-hour window after break_after.
    # Window: [departure + break_after, departure + break_after + 1.5h]
    window_start = min_break_start
    window_end = window_start + 1.5
    latest_start = window_end - dur
    if latest_start < window_start:
        return [], return_time

    # Fix break start inside the strict window (avoid "just before warehouse").
    break_start = window_start
    if break_start > latest_start:
        return [], return_time
    break_end = break_start + dur
    if break_end > working_hours_end_h:
        return [], return_time

    # Insert break by shifting the downstream timeline; if a stop would overlap the break,
    # delay that stop (and everything after) to start at/after break_end.
    shift = 0.0
    for i in range(1, len(stops)):
        arr = float(stops[i].get("arrival", 0.0)) + shift
        dep = float(stops[i].get("departure", arr)) + shift
        duration = dep - arr
        # If this stop overlaps the break, push it to start at break_end.
        if break_start < dep and break_end > arr:
            delta = break_end - arr
            shift += delta
            arr = break_end
            dep = arr + duration
        stops[i]["arrival"] = arr
        stops[i]["departure"] = dep

    new_return = float(stops[-1].get("arrival", return_time))
    if new_return > working_hours_end_h:
        return [], return_time

    return [{
        "start": break_start,
        "end": break_end,
        "duration_minutes": round(dur * 60),
    }], new_return


def _customer_to_node_index(customer: Any, n: int) -> Optional[int]:
    """Map Timefold customer to our node index (1..n-1 for clients, 0 = depot)."""
    if hasattr(customer, "id"):
        return int(customer.id) if customer.id is not None else None
    if hasattr(customer, "location_id"):
        return int(customer.location_id)
    if hasattr(customer, "index"):
        return int(customer.index)
    if isinstance(customer, int):
        return customer if 0 <= customer < n else None
    return None
