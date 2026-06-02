# FAQ, Data Format & Manager Q&A

This document covers: **solver input and how it works (high level)**, **data format (time and units)**, **solver timing**, and **questions a manager might ask** with suggested answers.

---

## 1. Solver input and how it works (high level)

### What input does the solver take?

The solver takes **three main inputs** (loaded from JSON, e.g. `data/bengaluru_realistic_vrp.json`):

| Input | Description |
|-------|-------------|
| **Warehouse** | One depot: latitude, longitude, name. All vehicles start and end here. |
| **Orders** | List of delivery stops: each has **location** (lat, lon), **demand** (units to deliver), **time_window** (earliest and latest arrival time, in hours), **service_time** (hours at stop). |
| **Vehicles** | List of vehicles: each has **capacity** (max load), **working_hours** (shift start and end, in hours). Optional **break_after_hours** and **break_duration_minutes** for driver breaks (one break per vehicle; not “max shift”). |

The JSON is validated (lat/lon in Bengaluru bounds, capacity > 0, time windows and working hours valid) before solving.

### How does it work internally (high level)?

1. **Build distance and time matrices**  
   The app calls **OSRM** (Open Source Routing Machine) to get **real road** travel distances (meters) and travel times (seconds) between every pair of locations (warehouse + all orders). No straight-line or fixed-speed assumptions.

2. **Build the optimization model**  
   **OR-Tools** is used to create a Vehicle Routing Problem model with:
   - **Capacity**: total demand on a route cannot exceed vehicle capacity.
   - **Time windows**: each order has an allowed arrival window; the solver uses a **±20 minute** flexible window internally to find feasible routes.
   - **Working hours**: each vehicle can only be used within its shift; cumulative time along the route is constrained.
   - **Driver breaks** (optional): if vehicle has `break_after_hours` and `break_duration_minutes`, one break is scheduled. OR-Tools: break **during the route** (start ≥ departure+break_after, end ≤ return to warehouse). VROOM: two-pass solve — break range **earliest start = departure + break_after**, **latest end = return − break_duration** (same as OR-Tools); see [VROOM_SOLVER.md](docs/VROOM_SOLVER.md#how-breaks-work-vroom).

3. **Solve**  
   OR-Tools searches for routes that minimize total distance (or time) while satisfying all constraints. It uses strategies like parallel cheapest insertion and guided local search; for large instances it runs for a time limit (e.g. 10 minutes).

4. **Extract and enrich**  
   The solution is converted to routes (ordered list of stops per vehicle). Then **OSRM Route API** is called to get **real-road geometry** for each route so the map shows roads instead of straight lines.

5. **Output**  
   Results are written to JSON, HTML report (with interactive map), and optionally a PNG route map. **Compliance** is checked against the **original** time windows (not the internal flexibility).

So in one sentence: *The solver takes warehouse, orders, and vehicles; gets real travel times/distances from OSRM; uses OR-Tools to assign orders to vehicles and sequence stops so capacity, time windows, and working hours are respected; then enriches routes with real-road geometry and writes the solution.*

---

## 2. Data format: time and units

### Time format

- **In the JSON input** (and in `dataa.py`), all times are in **decimal hours** from midnight (e.g. 24-hour day).
  - Examples: `8.0` = 08:00, `14.5` = 14:30, `18.0` = 18:00.
  - **time_window**: `[start, end]` in hours, e.g. `[9.0, 12.0]` = 9:00–12:00.
  - **working_hours**: `[start, end]` in hours, e.g. `[8.0, 18.0]` = 8:00–18:00.
  - **service_time**: hours spent at a stop, e.g. `0.25` = 15 minutes.

- **Inside the solver** (OR-Tools), time is stored in **hundredths of an hour** (integer) for precision.
  - Example: 9.5 hours → 950 hundredths.
  - Time windows and working hours are converted to hundredths when building the model.

- **In the output** (HTML/console), times are shown in **readable form** (e.g. 09:30) converted from decimal hours.

### Other units

| Quantity | Input (JSON) | Internal (solver) | Output |
|----------|--------------|-------------------|--------|
| **Location** | latitude, longitude (WGS84) | same | same |
| **Demand** | positive units per order | negative for delivery (OR-Tools convention) | units |
| **Capacity** | positive units per vehicle | same | units |
| **Distance** | — | from OSRM in meters; converted to 0.01 km for solver | km in reports |
| **Travel time** | — | from OSRM in seconds; converted to 0.01 h for solver | hours in reports |

### Time window generation (`dataa.py`)

- **Time window start**: **7:00** (not 6:00). Earliest window start is 7, latest window start is 15.
- **Time range**: All time windows fall within **7:00–18:00** (business hours).
- **Start hour**: random integer from **7** to **15** (so windows can start at 7:00, 8:00, … 15:00).
- **Duration**: random integer from 2 to 4 hours.
- **End hour**: start + duration, capped at 18:00.
- So each order’s window is **2–4 hours** wide, starts between **7:00 and 15:00**, and ends by **18:00**.

### Time window time range (quick reference)

| Item | Value |
|------|--------|
| **Earliest window start** | **7:00** (not 6:00) |
| **Latest window start** | 15:00 |
| **Latest window end** | 18:00 |
| **Overall range** | **7:00–18:00** (business hours) |
| **Window width** | 2–4 hours per order |

---

## 3. Solver timing

When you run `python main.py`, at the **end** of the run you see a **TIMING** block:

- **Load data**: time to read and validate the JSON.
- **OSRM matrices**: time to fetch (and possibly cache) distance/time matrices from OSRM.
- **Solver**: time OR-Tools spends solving (main optimization).
- **Extract solution**: time to convert the solver solution to routes.
- **Route geometry**: time to fetch real-road geometry from OSRM Route API for each route.
- **Write outputs**: time to write JSON, HTML, and optional PNG.
- **Total**: full runtime of `main.py`.

Use this to see where time is spent (often OSRM matrices and solver dominate).

---

## 4. Questions a manager might ask (and how to answer)

### “What input does the system take?”

“We take a JSON file with three things: one warehouse (depot) with latitude and longitude, a list of orders (each with location, demand, time window, and service time), and a list of vehicles (each with capacity and working hours). The data is validated for coordinates, positive capacity, and valid time windows and shifts.”

### “How do we get travel times and distances?”

“We use OSRM—Open Source Routing Machine—which uses real road network data. We call its Table API to get travel time and distance between every pair of locations, so we don’t assume straight lines or a fixed speed. For the map we also call the Route API to get the actual road path for each route.”

### “What constraints do we respect?”

“Four: (1) **Capacity**—each vehicle has a max load and we don’t exceed it. (2) **Time windows**—each order has an allowed arrival window and we aim to arrive within it (with a small internal flexibility to help feasibility). (3) **Working hours**—each vehicle only operates within its shift. (4) **Driver breaks** (optional)—if configured per vehicle (break_after_hours, break_duration_minutes), one break is scheduled per vehicle during the route (OR-Tools: after departure+break_after, before return to warehouse); see docs for OR-Tools and VROOM.”

### “How do we measure time window compliance?”

“Compliance is measured against the **original** customer time windows from the input. We count an order as compliant if arrival is within the original window **±20 minutes** (reporting tolerance). We report the percentage of orders within that band and whether the overall time-window constraint is satisfied.”

### “What does Total Time (per route or in the summary) mean?”

“**Total time** is **driving time only** — the sum of travel times between consecutive stops (from the OSRM time matrix). It does *not* include service time at stops, driver breaks, or wait time. So the elapsed time from departure to return (e.g. 10:08 to 17:31) is longer than the reported total time (e.g. 1.5 hrs driving).”

### “In what format is time in the data?”

“Time is in **decimal hours** from midnight: e.g. 8.0 is 8:00, 14.5 is 14:30. Time windows and working hours are [start, end] in those units. Service time is in hours too (e.g. 0.25 for 15 minutes). In reports we convert these to readable times like 08:00 or 14:30.”

### “How long does the solver take?”

“When you run `main.py`, it prints a timing breakdown at the end: load data, OSRM matrices, solver, extract, route geometry, and write outputs. Total time depends on problem size and OSRM; for our Bengaluru data with 1000 orders and 50 vehicles it’s typically on the order of a couple of minutes, with most time in OSRM and the solver.”

### “Can we use our own data?”

“Yes. The input is a JSON file with the same structure: warehouse, orders (with location, demand, time_window, service_time), and vehicles (capacity, working_hours). You can point to it with the `VRP_DATA` environment variable. Coordinates must be within the validated bounds (or we can adjust validation).”

### “What if we have more orders or vehicles?”

“The same pipeline supports different sizes. For very large instances we use batched OSRM calls and a solver time limit. The timing output helps see if we need to tune OSRM or solver limits.”

### “Why is time window compliance not 100%?”

“The solver uses a ±20 minute flexible window internally; compliance is reported against the original windows ±20 min. With default settings (Tech 3: max 21 stops, ±20 min flexible window, 20 min solver time for large instances) we can achieve 100% time-window compliance. If compliance drops, we can adjust max stops, flexible window, or solver time.”

### “What business problem does this solve?”

“We optimise delivery routes so we use less distance and time, respect customer time windows and vehicle capacity, and schedule driver breaks. That reduces fuel and labour cost, improves on-time delivery, and keeps drivers within legal limits.”

### “How do we measure success?”

“We look at total distance (lower = less fuel), total driving time, vehicle utilisation (higher = better use of fleet), and constraint compliance: time windows, working hours, and breaks. The HTML report and JSON give these metrics per route and overall.”

### “Why two solvers—OR-Tools and VROOM?”

“OR-Tools runs in-process and is fast for small and medium instances. VROOM runs via an API and we use **batching** for very large instances (split problem into chunks, solve each chunk, merge). So we have OR-Tools for day-to-day speed and VROOM for scaling when the problem is too big for a single solve.”

### “When do we use batching?”

“For VROOM, batching kicks in when orders × vehicles > 5000 (or when we set VROOM_USE_BATCH=1). We split into batches (e.g. 200 orders × 10 vehicles per batch), solve each batch, merge routes, then run a rescue pass for any unassigned orders. That keeps each API call tractable and avoids timeouts on large instances.”

### “What if we can’t serve all orders?”

“The solver tries to assign every order. If some stay unassigned (e.g. too many orders or too tight time windows), we report them. With VROOM batching we have a rescue pass that re-solves with only unassigned orders and under-used vehicles to try to place more. In production we’d flag unassigned orders for manual handling or next-day planning.”

### “What can go wrong in production?”

“Main risks: (1) OSRM or VROOM API down—we’d need fallback or retries. (2) No feasible solution—if time windows or capacity are too tight, we relax constraints or add vehicles. (3) Slow runs—we use time limits and batching; we can also cap problem size for real-time use. (4) Bad or missing data—we validate input; invalid rows can be skipped or corrected upstream.”

### “Can this scale to our real fleet size?”

“Yes. The same pipeline works for different sizes. We use batched OSRM calls and, for VROOM, batched solving when the problem is large. For very large fleets we’d tune batch sizes and time limits and possibly add OR-Tools batching (same idea as VROOM) so we keep solving in-process for speed.”

### “What’s the next step to production?”

“We’d need: (1) APIs or UI to feed live orders and fleet data. (2) Integration with WMS/TMS for orders and vehicle availability. (3) OSRM and, if using VROOM, the VROOM API hosted and monitored. (4) A process for unassigned orders and exceptions. (5) Configurable time limits and batch sizes for different scenarios (e.g. daily plan vs real-time).”

### “How do driver breaks work?”

“Each vehicle can have optional break parameters: break_after_hours (e.g. 4.5) and break_duration_minutes (e.g. 30). One break per vehicle is scheduled **during the route**: it starts at least that many hours after leaving the warehouse and ends before the vehicle returns. That matches ‘break after X hours of driving’ and keeps the break within the route, not after return.”

### “Is the data real or demo?”

“The current data (e.g. Bengaluru) is generated for demo—realistic locations and time windows. For production we’d plug in real warehouse, orders, and vehicles from our systems. The format (JSON with warehouse, orders, vehicles) stays the same; we’d point the system at live or exported data.”

---

## 5. Quick reference: data format summary
<!-- Example -->
| Field | Format | Example |
|-------|--------|--------|
| **Warehouse** | `latitude`, `longitude` (degrees), `name` | `13.0285`, `77.5197`, `"Peenya Hub"` |
| **Order location** | `latitude`, `longitude` (degrees) | `12.9352`, `77.6245` |
| **Order demand** | positive integer (units) | `5` |
| **Order time_window** | `[start, end]` in **decimal hours** | `[9.0, 12.0]` = 9:00–12:00 |
| **Order service_time** | decimal hours | `0.25` = 15 min |
| **Vehicle capacity** | positive integer (units) | `150` |
| **Vehicle working_hours** | `[start, end]` in **decimal hours** | `[8.0, 18.0]` = 8:00–18:00 |
| **Vehicle break_after_hours** | optional; decimal hours after **departure from warehouse** when break can start (OR-Tools: break must be during route, before return) | `4.5` |
| **Vehicle break_duration_minutes** | optional; break length in minutes | `30` |

All times in the JSON are **decimal hours from midnight**; the rest of the system converts to/from this format internally and for display. Breaks are documented in [CODE_EXPLAINED_osrm_and_solver.md](docs/CODE_EXPLAINED_osrm_and_solver.md#how-breaks-work-or-tools) (OR-Tools) and [VROOM_SOLVER.md](docs/VROOM_SOLVER.md#how-breaks-work-vroom) (VROOM).
service time: 8-10 min
time window:2-4 hour +-20 min