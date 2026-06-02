# PyVRP Integration Plan

Add **PyVRP** as a third solver (alongside OR-Tools and VROOM) with **minimal changes**: reuse the same data flow, OSRM matrices, and formatter; add a dedicated PyVRP solver module and entry point. Same constraints and same HTML/JSON output shape.

---

## 1. Goal

- **Entry point:** `main_pyvrp.py` (like `main_vroom.py`).
- **Solver module:** `src/pyvrp_solver.py` (like `src/vroom_solver.py`).
- **Input:** Same JSON (warehouse, orders, vehicles) → `load_real_data()` → `create_data_model()` → same `data` dict (distance/time matrices, time_windows, capacities, working hours, break params).
- **Constraints:** All that our other solvers use:
  - Capacity (per vehicle).
  - Time windows (per order).
  - Working hours (per vehicle: shift start/end).
  - Driver breaks (optional: break_after_hours, break_duration_minutes; during route, after departure, before return).
- **Output:** Same `solution_data` shape → `save_solution()`, `generate_html_report(..., solver_name="PyVRP")`, `generate_route_map()` → `output/pyvrp_solution.json`, `output/solution_pyvrp_report.html`, route map.

---

## 2. Data Flow (mirror VROOM)

```
JSON file → load_real_data() → warehouse, orders, vehicles
    → create_data_model(warehouse, orders, vehicles)  [solver.py]
    → data dict (distance_matrix, time_matrix, time_windows, vehicle_working_hours, etc.)
    → pyvrp_solver.solve_pyvrp(data)  [NEW]
    → solution_data (same shape as OR-Tools/VROOM)
    → check_constraint_compliance(), print_solution(), save_solution(), generate_html_report(), generate_route_map()
```

No change to `data_loader`, `solver.create_data_model`, or `formatter`. Only add PyVRP-specific build/solve/parse in `src/pyvrp_solver.py` and a thin `main_pyvrp.py`.

---

## 3. PyVRP Solver Module: `src/pyvrp_solver.py`

### 3.1 Responsibilities

- **Build PyVRP model** from our `data` dict (from `create_data_model`).
- **Solve** in-process (no HTTP, no JSON serialize/parse).
- **Convert** PyVRP result → our `solution_data` shape so the existing formatter works unchanged.

### 3.2 Build model from `data`

- **Depot:** One depot (index 0); use `data["locations"][0]`. PyVRP typically wants coordinates: use `data["locations"][0]` (lat, lon) for x/y if PyVRP uses Euclidean, or use a single depot node and supply a custom distance/duration matrix.
- **Clients:** One client per order (indices 1..n). For each: location, demand (`abs(order["demand"])`), time_window (start, end), service_time. PyVRP API: check docs for `add_client(..., time_window=(start, end), service=...)` (units: PyVRP often uses seconds or minutes; we have time in decimal hours / hundredths of hour in `data` → convert to PyVRP’s expected unit).
- **Vehicle types:** One type per vehicle (or one type with multiple vehicles) with:
  - `capacity` from `data["vehicle_capacities"]`.
  - Time window for shift: `data["vehicle_working_hours"]` (earliest start, latest end) → PyVRP vehicle time window / shift duration.
- **Edges / matrix:** We have `data["time_matrix"]` (in 0.01 h) and `data["distance_matrix"]` (in 0.01 km). PyVRP usually expects travel time and/or distance per edge. Add edges from our matrices (convert units to what PyVRP expects, e.g. seconds and meters).
- **Driver breaks:** PyVRP may support vehicle shift constraints or max duration; if it has explicit break support (e.g. break after X, duration Y), use it. Otherwise we can document “breaks not supported in PyVRP path” in v1 and add later, or approximate with a “break stop” if the API allows.

### 3.3 Solve

- Call PyVRP’s solve (e.g. `model.solve(stop=MaxRuntime(seconds))`).
- Get result object (routes per vehicle, visit order, arrival/departure times).

### 3.4 Convert result → `solution_data`

Produce the same structure as `solver.extract_solution()` / `parse_vroom_output()`:

- **routes:** List of dicts, one per vehicle:
  - `vehicle_id`, `route` (list of order ids or names), `stops` (list of dicts: `location`, `node_index`, `arrival`, `departure`, `load`), `distance`, `time`, `load`, `capacity`, `capacity_used_pct`, `return_time`, `breaks` (list of `{start, end, duration_minutes}`).
- **total_distance**, **total_time**, **orders_served**, **total_orders**, **all_orders_served**, **average_utilization**.

Use `data["locations"]`, `data["orders"]`, `data["distance_matrix"]`, `data["time_matrix"]` to compute distance/time per route and load/capacity. Time units: keep in decimal hours to match the rest of the app.

### 3.5 Optional: batching

- For very large instances, we could add batching (split orders/vehicles, solve per batch, merge, rescue pass) like VROOM. Not required for the first version; can be a follow-up.

---

## 4. Entry Point: `main_pyvrp.py`

Mirror `main_vroom.py` with minimal changes:

1. Load data: `load_real_data(data_file)`.
2. Optional: cap size with `PYVRP_MAX_ORDERS` / `PYVRP_MAX_VEHICLES` (like VROOM).
3. Build data model: `create_data_model(warehouse, orders, vehicles)`.
4. Solve: `from pyvrp_solver import solve_pyvrp`; `solution_data, error = solve_pyvrp(data)`; if error, print and exit.
5. Compliance: `check_constraint_compliance(data, solution_data)`.
6. Print: `print_solution(data, solution_data, compliance, ...)`.
7. Geometry: `get_route_geometry(waypoints)` per route (same as main_vroom).
8. Write: `save_solution(..., "output/pyvrp_solution.json")`, `generate_html_report(..., "output/solution_pyvrp_report.html", solver_name="PyVRP")`, `generate_route_map(..., "output/route_map_pyvrp.png")`.
9. Optional: `print_solution_table(...)`.
10. Print timing (load, OSRM, solve, extract, geometry, write).

No change to formatter: it already accepts `solver_name` and the same `solution_data`/`data`/`compliance` structures.

---

## 5. Constraints Mapping (summary)

| Our constraint      | PyVRP mapping |
|---------------------|----------------|
| Capacity            | Vehicle type capacity; client delivery demand. |
| Time windows        | Client time windows (service begin within window). |
| Working hours       | Vehicle type time window or shift (route start/end within shift). |
| Driver breaks       | If PyVRP supports breaks: map break_after_hours + break_duration_minutes (e.g. two-pass or vehicle break params). If not: v1 omit or document as future. |

---

## 6. Files to Add / Touch

| Action | File |
|--------|------|
| **Add** | `src/pyvrp_solver.py` — build model from `data`, solve, convert result to `solution_data`. |
| **Add** | `main_pyvrp.py` — entry point (load → create_data_model → solve_pyvrp → compliance → print/save/HTML/map). |
| **Add** | `docs/PYVRP_SOLVER.md` — short doc (like VROOM_SOLVER.md): input, constraints, output, env vars, how breaks work if supported). |
| **Touch** | `requirements.txt` — add `pyvrp` (with version pin, e.g. `pyvrp>=0.13`). |
| **Touch** | `README.md` — mention PyVRP as third solver and link to `docs/PYVRP_SOLVER.md`. |
| **No change** | `src/data_loader.py`, `src/solver.py` (create_data_model), `src/formatter.py`, `src/osrm_client.py`. |

---

## 7. Implementation Order

1. **Add dependency:** `pyvrp` in `requirements.txt`.
2. **Implement `src/pyvrp_solver.py`:**
   - Implement `solve_pyvrp(data) -> (solution_data, None) or (None, error_message)`.
   - Inside: build PyVRP model from `data` (depot, clients, vehicle types, edges from matrices), solve, convert result to our `solution_data` (routes, stops, times, loads, breaks if applicable).
   - Use PyVRP docs for exact API (Model, add_depot, add_client, add_vehicle_type, add_edge, solve, result structure).
3. **Implement `main_pyvrp.py`:** Copy `main_vroom.py`, replace VROOM calls with `solve_pyvrp`, output filenames `pyvrp_solution.json`, `solution_pyvrp_report.html`, `route_map_pyvrp.png`, solver_name="PyVRP".
4. **Test:** Run `python main_pyvrp.py` on existing data; check JSON/HTML and constraint compliance.
5. **Doc:** Add `docs/PYVRP_SOLVER.md` and README line.
6. **Optional:** Driver breaks in PyVRP (if API supports) or document as limitation for v1.

---

## 8. Unit / Format Details to Confirm from PyVRP Docs

- Time units in PyVRP (seconds vs minutes vs hours) for:
  - Client time windows.
  - Service duration.
  - Vehicle shift / time window.
- Distance/duration matrix: does PyVRP take a matrix (indexed by location) or only edges? Our `data` has full N×N time and distance matrices.
- Whether PyVRP supports explicit driver breaks (e.g. “break after X, duration Y” per vehicle). If yes, map our `break_after_hours` and `break_duration_minutes`; if no, document and optionally add later.

---

## 9. Success Criteria

- `python main_pyvrp.py` runs without error (with OSRM and data file available).
- Output: `output/pyvrp_solution.json`, `output/solution_pyvrp_report.html` (and optional route map) with same structure as OR-Tools/VROOM.
- Constraints: capacity, time windows, working hours respected (breaks if supported by PyVRP).
- Minimal code duplication: reuse `create_data_model`, formatter, and data loader; only PyVRP-specific logic in `pyvrp_solver.py` and `main_pyvrp.py`.
