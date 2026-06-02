# VROOM Solver Documentation

This document describes the **VROOM** integration: how the same VRP data and OSRM matrices are used with the VROOM API, how batched solving and the rescue pass work, and how **driver breaks** are handled.

For the OR-Tools solver and OSRM client, see [CODE_EXPLAINED_osrm_and_solver.md](CODE_EXPLAINED_osrm_and_solver.md).

---

## Overview

- **Entry point:** `main_vroom.py` (run: `python main_vroom.py`).
- **Data:** Same as OR-Tools: `load_real_data()` → warehouse, orders, vehicles. Same JSON (e.g. `data/bengaluru_realistic_vrp.json`).
- **Matrices:** Same as OR-Tools: `create_data_model(warehouse, orders, vehicles)` from `solver.py` → OSRM distance/time matrices; then converted to VROOM format (durations in seconds, distances in meters).
- **Solver:** VROOM API (e.g. `http://localhost:3000`). POST JSON to the **base URL** (vroom-express / vroom-docker do not use `/solve`).
- **Output:** Same shape as OR-Tools for reporting: `output/vroom_solution.json`, `output/solution_vroom_report.html`; formatter shows “VROOM” in the report footer.

---

## Module: `src/vroom_solver.py`

### Main functions

| Function | Purpose |
|----------|---------|
| `build_vroom_input(data, include_breaks, vehicle_break_windows)` | Build VROOM API input (vehicles, jobs, matrices). When `vehicle_break_windows` is set (two-pass), breaks use per-vehicle windows (after departure+break_after, before return). |
| `solve_vroom_with_breaks(data, api_url, timeout)` | **Main entry:** When any vehicle has break params, runs **two-pass** (solve without breaks → get departure/return per vehicle → re-solve with per-vehicle break windows). Otherwise single pass. Returns `(response_dict, None)` or `(None, error_message)`. |
| `solve_vroom(vroom_input, api_url, timeout)` | POST JSON to VROOM API. Returns `(response_dict, None)` on success or `(None, error_message)` on failure. |
| `solve_vroom_batched(data, api_url, batch_orders, batch_vehicles)` | Slice data into batches, call `solve_vroom_with_breaks` per batch (so breaks use two-pass when configured), merge routes; then **rescue pass** for unassigned orders. |
| `parse_vroom_output(vroom_response, data)` | Convert VROOM response to the same solution structure as OR-Tools (routes, stops, times, loads, **breaks**). |

### Batched solving

- When `orders × vehicles > 5000` or `VROOM_USE_BATCH=1`, `main_vroom.py` uses `solve_vroom_batched`.
- **Batch sizes:** `VROOM_BATCH_ORDERS` (default 200), `VROOM_BATCH_VEHICLES` (default 10). So each batch has at most 200 orders and 10 vehicles.
- Each batch is sent as a separate VROOM request; routes are merged. Orders unassigned in the first pass are collected; a **rescue pass** re-solves with only those orders and only vehicles that have capacity and were under-used (idle or light routes).
- This keeps API calls smaller and avoids timeouts on very large instances; you can increase batch sizes or disable batching for full problems if your API supports it.

### Configuration (environment)

| Variable | Meaning |
|----------|---------|
| `VRP_DATA` | JSON path (same as OR-Tools). |
| `VROOM_API_URL` | VROOM API base URL (default `http://localhost:3000`). **No** `/solve` suffix. |
| `VROOM_TIMEOUT` | Timeout in seconds for one POST (default 3600). |
| `VROOM_USE_BATCH` | Set to `1`/`true`/`yes` to force batched solving. |
| `VROOM_BATCH_ORDERS` | Max orders per batch (default 200). |
| `VROOM_BATCH_VEHICLES` | Max vehicles per batch (default 10). |
| `VROOM_MAX_ORDERS` / `VROOM_MAX_VEHICLES` | Cap problem size for faster runs (optional). |

---

## How breaks work (VROOM)

Driver breaks in VROOM are **optional** and use the same vehicle fields as OR-Tools: `break_after_hours` and `break_duration_minutes`. They are **not** “max shift” or working-hours; those are enforced by the vehicle `time_window` in VROOM.

**Break range:** When breaks are configured, we use a two-pass solve. The break time window per vehicle is **earliest start = departure from warehouse + break_after_hours**, **latest end = return to warehouse − break_duration** (break must finish before return). So the break can start anytime in **[departure + break_after, return − break_duration]** — same as OR-Tools.

1. **Input (build_vroom_input)**  
   For each vehicle that has both `break_after_hours` and `break_duration_minutes` (and duration > 0):
   - Break **duration** is sent in **seconds**: `break_duration_minutes * 60`.
   - Break **time window** (break range): With two-pass, we pass per-vehicle windows: **earliest start = departure from warehouse + break_after**, **latest end = return to warehouse − break_duration** (seconds from midnight). So the break range is **[departure + break_after, return − break_duration]** — same as OR-Tools: after departure, before return.  

When breaks are configured, we use a **two-pass solve**: first solve without breaks to get each vehicle's departure and return time, then re-solve with per-vehicle break windows **[departure + break_after, return − break_duration]** (same break range as OR-Tools).

   This is sent as `veh["breaks"] = [{ "id", "time_windows", "duration" }]` in the VROOM request.

2. **Solving**  
   VROOM schedules the break on the route so that it fits in the given time window and does not overlap job service. Travel and service times are respected.

4. **Output (parse_vroom_output)**  
   Steps with `type: "break"` in each route are parsed: `arrival` and `duration` (seconds) are converted to decimal hours. Each break is appended to `route_breaks` as `{ "start", "end", "duration_minutes" }`. Routes in the solution dict have a `"breaks"` list, same shape as OR-Tools.

5. **Reporting**  
   The same formatter and HTML report are used: “☕ Breaks” section, timeline, route cards, and “Break Constraint” in the console summary.

---

## Output files

- **JSON:** `output/vroom_solution.json` — same structure as OR-Tools solution (routes, breaks, compliance, etc.).
- **HTML:** `output/solution_vroom_report.html` — same report layout; footer shows “VROOM” as solver.

---

## Quick reference

- **Run:** `python main_vroom.py` (after OSRM is up and VROOM API is running on port 3000).
- **Data:** Same as OR-Tools; generate with `python dataa.py`.
- **Breaks:** Set per vehicle in JSON: `break_after_hours`, `break_duration_minutes`; VROOM uses two-pass (same as OR-Tools): break after (departure + break_after), end before (return − break_duration); solution breaks appear in routes and reports.
