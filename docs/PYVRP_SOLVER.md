# PyVRP Solver Documentation

This document describes the **PyVRP** integration: same VRP data and OSRM matrices as OR-Tools/VROOM, solve in-process with the PyVRP library, output same JSON/HTML shape.

For the OR-Tools solver and OSRM client, see [CODE_EXPLAINED_osrm_and_solver.md](CODE_EXPLAINED_osrm_and_solver.md). For VROOM, see [VROOM_SOLVER.md](VROOM_SOLVER.md).

---

## Overview

- **Entry point:** `main_pyvrp.py` (run: `python main_pyvrp.py`).
- **Data:** Same as OR-Tools: `load_real_data()` → warehouse, orders, vehicles. Same JSON (e.g. `data/bengaluru_realistic_vrp.json`).
- **Matrices:** Same as OR-Tools: `create_data_model(warehouse, orders, vehicles)` from `solver.py` → OSRM distance/time matrices; PyVRP model is built from this `data` dict (edges use our time/distance matrices).
- **Solver:** **PyVRP** (in-process Python library). No HTTP, no API. Install with `pip install pyvrp`.
- **Output:** Same shape as OR-Tools for reporting: `output/pyvrp_solution.json`, `output/solution_pyvrp_report.html`; formatter shows “PyVRP” in the report footer.

---

## Module: `src/pyvrp_solver.py`

### Main function

| Function | Purpose |
|----------|---------|
| `solve_pyvrp(data)` | Build PyVRP model from `data` (depot, clients with time windows and service, vehicle types with capacity and working hours, edges from time/distance matrices), solve (MaxRuntime), convert result to our `solution_data` shape. Returns `(solution_data, None)` or `(None, error_message)`. |

### Constraints

- **Capacity:** Vehicle type capacity; client delivery demand.
- **Time windows:** Same flexible technique as OR-Tools — **hard range = original ±20 min** (clamped to vehicle working hours). The solver may schedule arrival in this expanded window; compliance is still reported against the original window. PyVRP has no soft-bound API, so only the expanded hard window is used (no penalty for preferring the original window inside the solver).
- **Working hours:** Per-vehicle type time window (tw_early, tw_late) for shift start/end.
- **Driver breaks:** Not supported in this PyVRP integration (v1). Routes have empty `breaks`. Use OR-Tools or VROOM if you need break scheduling.

### Configuration (environment)

| Variable | Meaning |
|----------|---------|
| `VRP_DATA` | JSON path (same as OR-Tools). |
| `PYVRP_MAX_RUNTIME` | Solver time limit in seconds (default 60). |
| `PYVRP_MAX_ORDERS` / `PYVRP_MAX_VEHICLES` | Cap problem size for faster runs (optional). |

---

## Output files

- **JSON:** `output/pyvrp_solution.json` — same structure as OR-Tools solution (routes, stops, totals; no breaks).
- **HTML:** `output/solution_pyvrp_report.html` — same report layout; footer shows “PyVRP” as solver.

---

## Quick reference

- **Run:** `python main_pyvrp.py` (after OSRM is up; no VROOM API needed). Install PyVRP: `pip install pyvrp`.
- **Data:** Same as OR-Tools; generate with `python dataa.py`.
- **Breaks:** Not supported in PyVRP path; use OR-Tools or VROOM for driver breaks.
