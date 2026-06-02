# Timefold Solver Documentation

This document describes the **Timefold** integration: same VRP data and OSRM matrices as OR-Tools/VROOM/PyVRP, solve in-process with the Timefold library, output same JSON/HTML shape.

For the OR-Tools solver and OSRM client, see [CODE_EXPLAINED_osrm_and_solver.md](CODE_EXPLAINED_osrm_and_solver.md). For VROOM, see [VROOM_SOLVER.md](VROOM_SOLVER.md). For PyVRP, see [PYVRP_SOLVER.md](PYVRP_SOLVER.md).

---

## Overview

- **Entry point:** `main_timefold.py` (run: `python main_timefold.py`).
- **Data:** Same as OR-Tools: `load_real_data()` → warehouse, orders, vehicles. Same JSON (e.g. `data/bengaluru_realistic_vrp.json`).
- **Matrices:** Same as OR-Tools: `create_data_model(warehouse, orders, vehicles)` from `solver.py` → OSRM distance/time matrices; Timefold model is built from this `data` dict (when API integration is complete).
- **Solver:** **Timefold** (in-process Python library). No HTTP, no API. Install with `pip install timefold` (**Python 3.10+** required). **Java Runtime (JRE/JDK 17+)** is also required; set `JAVA_HOME` if needed (e.g. `export JAVA_HOME=/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home`).
- **Output:** Same shape as OR-Tools for reporting: `output/timefold_solution.json`, `output/solution_timefold_report.html`; formatter shows “Timefold” in the report footer.

---

## Module: `src/timefold_solver.py`

### Main function

| Function | Purpose |
|----------|---------|
| `solve_timefold(data)` | Build Timefold problem from `data` (depot, customers, vehicles, time/distance matrices), solve (time limit), convert result to our `solution_data` shape. Returns `(solution_data, None)` or `(None, error_message)`. |

### Constraints

- **Capacity:** Vehicle capacity; customer delivery demand.
- **Time windows:** Customer time windows (strict; **no ±20 min flexible window** in this integration).
- **Working hours:** Per-vehicle shift (start/end time window).
- **Driver breaks:** Supported via **post-hoc placement** (same semantics as OR-Tools/VROOM): break is placed in the first valid gap after (departure + `break_after_hours`) and before return; duration `break_duration_minutes`. Uses `vehicle_break_after_hundredths` and `vehicle_break_duration_hundredths` from the data model. Routes include `breaks` for compliance and HTML report.

### Configuration (environment)

| Variable | Meaning |
|----------|---------|
| `VRP_DATA` | JSON path (same as OR-Tools). |
| `TIMEFOLD_MAX_RUNTIME` | Solver time limit in seconds (default 60). |
| `TIMEFOLD_MAX_ORDERS` / `TIMEFOLD_MAX_VEHICLES` | Cap problem size for faster runs (optional). |

---

## Implementation status

- **Data flow:** In place (load → create_data_model → solve_timefold → formatter).
- **Solution conversion:** Implemented (`_convert_solution` maps Timefold solution → our `solution_data`).
- **Build & solve:** `_run_timefold(data)` builds the Timefold domain (Depot, Customer, Vehicle, VRPSolution) with `@planning_solution` / `@planning_entity` and a minimal constraint provider, creates the solver with a time limit, and solves. Implemented and tested with Timefold 1.24 (Python 3.12, OpenJDK 17).

---

## Output files

- **JSON:** `output/timefold_solution.json` — same structure as OR-Tools solution (routes, stops, totals, breaks when configured).
- **HTML:** `output/solution_timefold_report.html` — same report layout; footer shows “Timefold” as solver.

---

## Quick reference

- **Run:** `python main_timefold.py` (after OSRM is up; no VROOM API needed). Use **Python 3.10+** and a **Java Runtime** (e.g. OpenJDK 17). Install Timefold: `pip install timefold`. If Java is not on PATH, set `JAVA_HOME` (e.g. `export JAVA_HOME=/path/to/jdk`).
- **Data:** Same as OR-Tools; generate with `python dataa.py`.
- **Breaks:** Supported (post-hoc placement; same data fields as OR-Tools: `break_after_hours`, `break_duration_minutes` per vehicle).
- **Time windows:** Strict (original window only; no ±20 min flexible window).
