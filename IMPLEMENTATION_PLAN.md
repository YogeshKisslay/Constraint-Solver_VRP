# 🚚 VRP Implementation Plan (Logistics Optimization — Current Version)

> **Status**: Implemented. This document describes the **current** project: delivery-only VRP using **real Bengaluru data** (latitude/longitude), **OSRM** for travel times/distances (no Euclidean, no hardcoded speed), and outputs to JSON, HTML report, and route map.

## Overview

Last-mile logistics optimization using Google OR-Tools with:

- **Real data**: Warehouse and orders in latitude/longitude (e.g. Bengaluru), loaded from `data/bengaluru_realistic_vrp.json`
- **OSRM**: Real road distance (meters) and travel time (seconds) via OSRM Table API — no Euclidean distance, no fixed speed
- **Constraints**: Vehicle capacity, time windows, working hours, optional driver breaks

The system is **delivery-only** (no pickup). Vehicles start loaded at the depot, deliver to customers, and return empty. **Two solvers**: OR-Tools (`main.py`) and VROOM (`main_vroom.py`); same data and OSRM; VROOM supports batched solving and rescue pass.

**Scale**: Default 1000 orders, 50 vehicles (from JSON). OSRM requests are batched (≤ 100 locations per call) and cached under `cache/osrm/`.

---

## 1. ASSUMPTIONS

### Problem Setup

#### Depot/Warehouse
- Single warehouse; start and end for all vehicles
- **Location**: latitude, longitude (from JSON; e.g. Peenya Central Logistics Hub)

#### Orders (delivery-only)
Each order has:
- **Location** (latitude, longitude) — internal format `(lat, lon)`
- **Demand** (units) — stored as **negative** for delivery
- **Time window** (earliest, latest) in decimal hours
- **Service time** (hours)
- **Type** — `"delivery"`

#### Vehicles
Each vehicle has:
- **Capacity** (units)
- **Working hours** (start, end) in decimal hours
- **Optional breaks**: `break_after_hours` (e.g. 4.5), `break_duration_minutes` (e.g. 30) — one break per vehicle, not “max shift”
- **No speed** — travel times come from OSRM

### Technical Assumptions
- **Distance & time**: From OSRM Table API (`/table/v1/driving/{lon,lat;...}?annotations=distance,duration`); meters → km, seconds → decimal hours internally
- **Coordinates**: Latitude, longitude (WGS84); map axes labeled Latitude / Longitude
- **Time windows**: Soft constraints (preferred via penalties; see solver)
- **Working hours**: Hard constraint — start ≥ shift start, return ≤ shift end
- **Objective**: Minimize total distance (time reported as metric)

### Data Source & Validation
- **Input**: `data/bengaluru_realistic_vrp.json` (or path in `VRP_DATA`)
- **Validation**: Lat 12.8–13.2, Lon 77.4–77.8; capacity > 0; working hours and time windows valid
- **Loader**: `src/data_loader.load_real_data(filename)` converts JSON to solver format

---

## 2. DATA STRUCTURE (Real Bengaluru)

### Warehouse (from JSON)
```python
warehouse = {
    "id": 0,
    "name": "Peenya Central Logistics Hub",
    "location": (latitude, longitude)   # e.g. (13.0285, 77.5197)
}
```

### Orders (from JSON → solver format)
```python
orders = [
    {
        "id": 1,
        "type": "delivery",
        "location": (lat, lon),
        "demand": -5,           # Negative = delivery
        "time_window": (start, end),
        "service_time": 0.25
    },
    # ...
]
```

### Vehicles (from JSON)
```python
vehicles = [
    {"id": 1, "capacity": 150, "working_hours": (8.0, 18.0)},
    # ...
]
```

---

## 3. SOLVER ARCHITECTURE

### Step 1: Create Data Model (`create_data_model`)
- Combine warehouse + orders into location list `[(lat, lon), ...]`
- Call **OSRM** via `osrm_client.get_osrm_time_distance_matrix(locations)` → distance (m), time (s)
- Convert: meters → 0.01 km units; seconds → 0.01 h (hundredths) for OR-Tools
- Build demands, vehicle capacities, time windows, service times, working hours
- **No Euclidean distance, no speed** — all from OSRM (with haversine fallback for cross-blocks when batching)

### Step 2: Create Routing Model (`create_routing_model`)
- `RoutingIndexManager` (locations, vehicles, depot)
- `RoutingModel`
- Callbacks: distance, demand, time
- **Capacity dimension**: delivery-only — vehicles start with route demand, decrease at each stop, end at 0
- **Time dimension**: travel + service, time windows at nodes, depot and working-hour bounds
- Optional: `allow_partial_solution` — if False, all orders must be served

---

## 4. CONSTRAINT MODELING

### A. Capacity Constraint
- **Delivery-only**: cumulative load starts at sum of demands on the route, decreases at each delivery, ends at 0 at depot

### B. Time Window Constraint
- Time dimension with travel + service
- Time windows at each order
- Depot and vehicle availability via working hours
- Early arrival → wait until window opens

### C. Working Hours Constraint
- Via time dimension: start ≥ shift start, end ≤ shift end
- Drivers must return before shift end

### D. Driver Breaks (optional)
- **OR-Tools**: Per-vehicle `break_after_hours` and `break_duration_minutes`; one FixedDurationIntervalVar per vehicle. Break must be **during the route**: start ≥ departure from warehouse + break_after, end ≤ return to warehouse (not after return). Attached to Time dimension via SetBreakIntervalsOfVehicle. See [CODE_EXPLAINED_osrm_and_solver.md](docs/CODE_EXPLAINED_osrm_and_solver.md#how-breaks-work-or-tools).
- **VROOM**: Same parameters sent as break objects with time windows and duration in seconds (window from shift_start+break_after). See [VROOM_SOLVER.md](docs/VROOM_SOLVER.md#how-breaks-work-vroom).

---

## 5. SEARCH STRATEGY

- **First solution**: `PATH_CHEAPEST_ARC` (or equivalent)
- **Local search / metaheuristic**: As configured in solver (e.g. guided local search) when runtime allows
- **Time limit**: Tunable for demo vs. larger runs

---

## 6. SOLUTION FLOW (As Implemented)

1. **Load real data** — `load_real_data("data/bengaluru_realistic_vrp.json")` → warehouse, orders, vehicles (validated)
2. **Create data model** — `create_data_model(warehouse, orders, vehicles)` → calls OSRM for distance/time matrices
3. **Create routing model** — `create_routing_model(data, allow_partial_solution)`
4. **Solve** — `solve_vrp(data, routing, manager, search_parameters)`
5. **Extract & output**:
   - `extract_solution()` → structured routes, loads, times
   - `check_constraint_compliance()`, `print_solution()` → console
   - `save_solution()` → `output/solution.json`
   - `generate_html_report()` → `output/solution_report.html` (map axes: Latitude / Longitude)
   - `generate_route_map()` → `output/route_map.png` (if matplotlib available)
   - `print_solution_table()` → table (if tabulate available)

---

## 7. OUTPUT FORMAT (Manager-Friendly)

- **Console**: Problem summary, per-vehicle routes with stops, arrival/departure, load, distance, time, capacity used, time-window and working-hours compliance  
- **JSON**: `output/solution.json` — full solution and compliance  
- **HTML**: `output/solution_report.html` — formatted report for sharing/presenting  
- **Map**: `output/route_map.png` — route visualization (optional, requires matplotlib)

Example summary:
```
SOLUTION SUMMARY:
   Total Distance: 7055.9 km
   Total Time: 136.0 hours
   Orders Served: 1000 / 1000 ✓
   Average Vehicle Utilization: 88.9%
   Time Window Compliance: 86.8%
```

---

## 8. PROGRAM STRUCTURE (Current)

```
main.py                          # Entry point (OR-Tools) — run: python main.py
main_vroom.py                    # Entry point (VROOM) — run: python main_vroom.py (see docs/VROOM_SOLVER.md)
│
├── Load real data
│   └── load_real_data(VRP_DATA or "data/bengaluru_realistic_vrp.json")
│
├── src/data_loader.py
│   └── load_real_data(filename)  # Validate lat/lon, capacity, working hours, time windows
│
├── src/osrm_client.py
│   └── get_osrm_time_distance_matrix(locations)  # Distance (m), time (s); batching & cache
│
├── src/solver.py
│   ├── create_data_model(warehouse, orders, vehicles)  # Uses OSRM, no Euclidean/speed; break params
│   ├── create_routing_model(data, allow_partial_solution)  # Breaks via SetBreakIntervalsOfVehicle
│   ├── solve_vrp(...)
│   └── extract_solution(...)  # Includes route breaks (solver or fallback)
│
├── src/vroom_solver.py
│   ├── build_vroom_input(data, include_breaks, vehicle_break_windows)  # Vehicles, jobs, matrices; breaks (two-pass: after departure+break_after, before return)
│   ├── solve_vroom_with_breaks(data)  # Two-pass when breaks configured; else single pass
│   ├── solve_vroom() / solve_vroom_batched()  # Batched uses solve_vroom_with_breaks per batch
│   └── parse_vroom_output()  # Same shape as OR-Tools (routes, breaks)
│
└── src/formatter.py
    ├── check_constraint_compliance(...)
    ├── print_solution(...)
    ├── save_solution(...)           → output/solution.json
    ├── generate_html_report(...)   → output/solution_report.html (Latitude / Longitude axes)
    ├── generate_route_map(...)     → output/route_map.png (optional)
    └── print_solution_table(...)    → console table (optional)
```

**Directory layout:**
```
Contraint-SolverVRP/
├── main.py
├── dataa.py                       # Generates data/bengaluru_realistic_vrp.json
├── data/
│   └── bengaluru_realistic_vrp.json   # VRP input (lat/lon)
├── src/
│   ├── __init__.py
│   ├── data_loader.py
│   ├── osrm_client.py
│   ├── solver.py
│   ├── vroom_solver.py
│   └── formatter.py
├── cache/osrm/                    # OSRM response cache (created on run)
├── output/
│   ├── solution.json
│   ├── solution_report.html
│   └── route_map.png
├── requirements.txt
└── IMPLEMENTATION_PLAN.md
```

---

## 9. CONFIGURATION (Current Defaults)

| Parameter | Value |
|-----------|--------|
| Data file | `data/bengaluru_realistic_vrp.json` (or `VRP_DATA`) |
| OSRM base | `http://localhost:5000` (or `OSRM_BASE_URL`) |
| Coordinates | Latitude, longitude (WGS84) |
| Distance/time | From OSRM Table API (no Euclidean, no speed) |
| Partial solutions | Off (all orders must be served) |
| Time format | Decimal hours (e.g. 16.5 = 4:30 PM) |
| Map axes | Latitude / Longitude |
| Objective | Minimize total distance |

---

## 10. INFEASIBILITY HANDLING

If no solution is found, the script reports that no solution was found. Typical levers:

- Increase vehicle capacity or number of vehicles  
- Widen or relax time windows  
- Extend working hours  

Guidance can be extended in the main script or in the HTML/JSON output.

---

## 11. DEPENDENCIES

- **Python**: 3.7+
- **Required**: `ortools`
- **OSRM**: Table service on port 5000 (or `OSRM_BASE_URL`)
- **Optional**: `tabulate` (console tables), `matplotlib` (route map)

Install:
```bash
pip install -r requirements.txt
```

---

## 12. HOW TO RUN

1. **Generate real data** (once): `python dataa.py` → `data/bengaluru_realistic_vrp.json`
2. **Start OSRM** on port 5000 (Table API: `/table/v1/driving/{lon,lat;...}?annotations=distance,duration`)
3. **Run solver**: `python main.py` (or `python3 main.py`)

**Outputs:**
- Console: loaded data summary + solution + per-vehicle details  
- `output/solution.json` — solution and compliance  
- `output/solution_report.html` — open in browser (map axes: Latitude / Longitude)  
- `output/route_map.png` — if matplotlib is installed  
- `cache/osrm/` — cached OSRM responses (optional, speeds reruns)

---

## 13. MANAGER-READY SUMMARY

> “This is a **delivery-only** last-mile routing prototype using **real Bengaluru locations** (latitude/longitude) and **real road travel times** from OSRM—no synthetic coordinates or hardcoded speed. It respects vehicle capacity, customer time windows, and driver working hours, and minimizes total distance. Data is loaded from a JSON file and validated; distance and time come from OSRM. Results are available as JSON, an HTML report (map axes: Latitude / Longitude), and an optional route map.”

---

## 14. IMPLEMENTATION STATUS

| Step | Status |
|------|--------|
| Real data loader + validation (lat/lon, capacity, time windows) | ✅ |
| OSRM client (distance m, time s; batching, cache) | ✅ |
| Solver uses OSRM matrices (no Euclidean, no speed) | ✅ |
| OR-Tools model (capacity, time windows, working hours, breaks) | ✅ |
| VROOM solver (batched, rescue pass, breaks) | ✅ |
| Solution extraction & compliance (breaks in report) | ✅ |
| Console output | ✅ |
| JSON output | ✅ |
| HTML report (Latitude / Longitude axes) | ✅ |
| Route map (optional) | ✅ |
| Table output (optional) | ✅ |

All items above are implemented in the current codebase.
