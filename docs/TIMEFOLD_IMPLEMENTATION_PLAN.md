# Timefold Integration Plan

Add **Timefold** as a fourth solver (alongside OR-Tools, VROOM, PyVRP) with **minimal changes**: reuse the same data flow, OSRM matrices, and formatter; add a dedicated Timefold solver module and entry point. Same constraints and same HTML/JSON output shape.

---

## 1. Goal

- **Entry point:** `main_timefold.py` (like `main_pyvrp.py`).
- **Solver module:** `src/timefold_solver.py` (like `src/pyvrp_solver.py`).
- **Input:** Same JSON (warehouse, orders, vehicles) → `load_real_data()` → `create_data_model()` → same `data` dict (distance/time matrices, time_windows, capacities, working hours).
- **Constraints:** Map to Timefold where supported:
  - Capacity (per vehicle).
  - Time windows (per order).
  - Working hours (per vehicle: shift start/end).
  - Driver breaks: document as v1 limitation if Timefold Python does not support, or map if it does.
- **Output:** Same `solution_data` shape → `save_solution()`, `generate_html_report(..., solver_name="Timefold")`, `generate_route_map()` → `output/timefold_solution.json`, `output/solution_timefold_report.html`, route map.

---

## 2. Data Flow (mirror PyVRP)

```
JSON file → load_real_data() → warehouse, orders, vehicles
    → create_data_model(warehouse, orders, vehicles)  [solver.py]
    → data dict (distance_matrix, time_matrix, time_windows, vehicle_working_hours, etc.)
    → timefold_solver.solve_timefold(data)  [NEW]
    → solution_data (same shape as OR-Tools/VROOM/PyVRP)
    → check_constraint_compliance(), print_solution(), save_solution(), generate_html_report(), generate_route_map()
```

No change to `data_loader`, `solver.create_data_model`, or `formatter`. Only add Timefold-specific build/solve/parse in `src/timefold_solver.py` and a thin `main_timefold.py`.

---

## 3. Timefold Solver Module: `src/timefold_solver.py`

### 3.1 Responsibilities

- **Build Timefold domain** from our `data` dict (Depot, Customer entities, Vehicle entities with customer lists, and distance/duration data).
- **Solve** in-process using Timefold Solver Python API.
- **Convert** Timefold solution → our `solution_data` shape so the existing formatter works unchanged.

### 3.2 Timefold Python API (to confirm)

- **Package:** `timefold` (recommended) or `timefold-solver`; Python ≥3.10.
- **Domain model:** Typically `@PlanningEntity` for Vehicle with `@PlanningListVariable` of Customer; Depot and Customer as problem facts; shadow variables for arrival times. Exact class names and decorators from Timefold docs.
- **Distance/duration:** Check whether Timefold accepts an external **matrix** (our `data["time_matrix"]`, `data["distance_matrix"]`) or only Haversine/OSRM integration. If matrix is supported, pass our OSRM-derived matrices (with unit conversion: our time in 0.01 h → seconds, distance in 0.01 km → meters if required).
- **Time windows:** Customer ready/due times; vehicle shift start/end. Our units: hundredths of hour in `data` → convert to Timefold’s unit (likely seconds).
- **Driver breaks:** If Timefold Python supports break constraints, map `break_after_hours` and `break_duration_minutes`; otherwise document “breaks not supported in Timefold path” for v1.

### 3.3 Build model from `data`

- **Depot:** One depot (index 0); use `data["locations"][0]`, depot time window from vehicle working hours or depot time window in `data["time_windows"][0]`.
- **Customers:** One per order (indices 1..n). For each: location (lat/lon or index), demand, time window (start, end), service time. Convert units to Timefold’s expected (seconds/meters if needed).
- **Vehicles:** One vehicle per `data["num_vehicles"]`; each with capacity from `data["vehicle_capacities"]`, shift (working hours) from `data["vehicle_working_hours"]`. Initial solution: empty customer lists or a simple assignment heuristic.
- **Travel:** If Timefold accepts a callback or matrix: provide `data["time_matrix"]` and `data["distance_matrix"]` (converted). Otherwise use their Haversine/OSRM and document that we use their built-in (no our OSRM matrices in Timefold path) for v1.

### 3.4 Solve

- Call Timefold’s solve API (e.g. `Solver.solve(problem)` or equivalent) with a time limit (env `TIMEFOLD_MAX_RUNTIME`, default 60 seconds).
- Get solution: for each vehicle, ordered list of customers and arrival/departure times (from shadow variables or solution inspector).

### 3.5 Convert result → `solution_data`

Same structure as PyVRP/OR-Tools:

- **routes:** List of dicts: `vehicle_id`, `route` (names), `stops` (location, node_index, arrival, departure, load), `distance`, `time`, `load`, `capacity`, `capacity_used_pct`, `return_time`, `breaks` (empty if not supported).
- **total_distance**, **total_time**, **orders_served**, **total_orders**, **all_orders_served**, **average_utilization**.

Use `data["locations"]`, `data["orders"]`, `data["distance_matrix"]`, `data["time_matrix"]` to compute distances/times and loads. Keep arrival/departure in decimal hours for formatter compatibility.

### 3.6 Time windows: strict only (no ±20 min flexible window)

- Timefold integration uses **strict** customer time windows (original window only). We are **not** adding the ±20 min flexible window for Timefold in this version.

---

## 4. Entry Point: `main_timefold.py`

Mirror `main_pyvrp.py` with minimal changes:

1. Load data: `load_real_data(data_file)`.
2. Optional: cap size with `TIMEFOLD_MAX_ORDERS` / `TIMEFOLD_MAX_VEHICLES`.
3. Build data model: `create_data_model(warehouse, orders, vehicles)`.
4. Solve: `solve_timefold(data)`; on error print and exit.
5. Compliance: `check_constraint_compliance(data, solution_data)`.
6. Print: `print_solution(data, solution_data, compliance, ...)`.
7. Geometry: `get_route_geometry(waypoints)` per route.
8. Write: `save_solution(..., "output/timefold_solution.json")`, `generate_html_report(..., "output/solution_timefold_report.html", solver_name="Timefold")`, `generate_route_map(..., "output/route_map_timefold.png")`.
9. Print timing (load, OSRM, solve, extract, geometry, write).

---

## 5. Constraints Mapping (summary)

| Our constraint   | Timefold mapping |
|------------------|------------------|
| Capacity         | Vehicle capacity; customer demand. |
| Time windows     | Customer ready/due (and optional ±20 min flexible window). |
| Working hours    | Vehicle shift (start/end time window). |
| Driver breaks    | If supported: map break_after + duration; else document as not supported in v1. |

---

## 6. Files to Add / Touch

| Action | File |
|--------|------|
| **Add** | `src/timefold_solver.py` — build domain from `data`, solve, convert result to `solution_data`. |
| **Add** | `main_timefold.py` — entry point (load → create_data_model → solve_timefold → compliance → print/save/HTML/map). |
| **Add** | `docs/TIMEFOLD_SOLVER.md` — short doc (input, constraints, output, env vars, breaks if supported). |
| **Touch** | `requirements.txt` — add `timefold` (or `timefold-solver`) with version note; require Python ≥3.10 if needed. |
| **Touch** | `README.md` — mention Timefold as fourth solver and link to `docs/TIMEFOLD_SOLVER.md`. |
| **No change** | `src/data_loader.py`, `src/solver.py` (create_data_model), `src/formatter.py`, `src/osrm_client.py`. |

---

## 7. Implementation Order

1. **Confirm Timefold Python API:** Install `timefold` (or `timefold-solver`), run a minimal VRP example from their docs; confirm input format (domain classes, matrix vs Haversine), solution structure (vehicle → customer order, arrival times), and units (seconds, meters).
2. **Add dependency:** `timefold` in `requirements.txt` (and Python version if 3.10+).
3. **Implement `src/timefold_solver.py`:**
   - `solve_timefold(data) -> (solution_data, None) or (None, error_message)`.
   - Build Timefold problem from `data` (depot, customers, vehicles, travel matrix/callback).
   - Solve with time limit; parse solution into routes/stops/times/loads.
   - Convert to our `solution_data` (routes, total_distance, total_time, orders_served, etc.).
4. **Implement `main_timefold.py`:** Copy `main_pyvrp.py`, replace solver with `solve_timefold`, output filenames `timefold_solution.json`, `solution_timefold_report.html`, `route_map_timefold.png`, solver_name="Timefold".
5. **Test:** Run `python main_timefold.py`; check JSON/HTML and compliance.
6. **Doc:** Add `docs/TIMEFOLD_SOLVER.md` and README line.

---

## 8. Details to Confirm from Timefold Docs

- **Package name:** `timefold` vs `timefold-solver` (archived); which to depend on.
- **Python version:** 3.10+ requirement.
- **Input:** Domain model (Depot, Customer, Vehicle) and whether a **distance/duration matrix** can be supplied (so we reuse our OSRM matrices); if not, document using their Haversine/OSRM and accept different travel costs than OR-Tools/VROOM/PyVRP.
- **Units:** Time (seconds vs minutes), distance (meters vs km) for time windows, service, and travel.
- **Solution API:** How to iterate vehicles and their customer sequence + arrival/departure times.
- **Driver breaks:** Supported or not in Python API.

---

## 9. Success Criteria

- `python main_timefold.py` runs without error (with OSRM and data file available).
- Output: `output/timefold_solution.json`, `output/solution_timefold_report.html` (and optional route map) with same structure as other solvers.
- Constraints: capacity, time windows, working hours respected (breaks if supported).
- Minimal duplication: reuse `create_data_model`, formatter, data loader; only Timefold-specific logic in `timefold_solver.py` and `main_timefold.py`.
