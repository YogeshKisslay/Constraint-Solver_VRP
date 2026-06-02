# Line-by-Line Code Explanation: osrm_client.py & solver.py

---

## Part 1: `src/osrm_client.py`

This module talks to an OSRM server to get **real-road** travel times and distances (and route geometry for maps). It uses the Table API for matrices and the Route API for geometry.

---

### Module docstring (lines 1–7)
- Describes the file: OSRM client for real road travel times/distances, Table API for matrices, batching (100 locations), local JSON cache, Route API for geometry.

---

### Imports (lines 9–16)
- **json** — parse OSRM JSON responses.
- **math** — for `sin`, `cos`, `radians`, `asin`, `sqrt` in the haversine formula.
- **os** — paths and environment (e.g. `OSRM_BASE_URL`).
- **hashlib** — build a short hash of coordinates for cache filenames.
- **urllib.parse** — URL-encode the coordinates string for the request path.
- **urllib.request** / **urllib.error** — HTTP requests and error handling.
- **typing** — type hints: `List`, `Tuple`, `Optional`.

---

### Constants (lines 18–24)
- **OSRM_BASE** — OSRM server URL; from env `OSRM_BASE_URL` or `http://localhost:5000`.
- **TABLE_SERVICE** — path for the Table API: `/table/v1/driving`.
- **ROUTE_SERVICE** — path for the Route API: `/route/v1/driving`.
- **BATCH_SIZE = 100** — max locations per Table API request (OSRM limit).
- **CACHE_DIR** — directory for cached Table responses: `cache/osrm/` under the project.
- **FALLBACK_SPEED_KMH = 25.0** — when we don’t call OSRM for a pair (e.g. cross-block), we estimate time from haversine distance using this speed (km/h).

---

### `_haversine_meters(lat1, lon1, lat2, lon2)` (lines 26–34)
- **Purpose:** Approximate straight-line distance (meters) between two WGS84 points.
- **R = 6371000** — Earth’s radius in meters.
- **dlat, dlon** — latitude/longitude differences converted to radians.
- **a** — haversine formula intermediate: `sin²(Δlat/2) + cos(lat1)*cos(lat2)*sin²(Δlon/2)`.
- **c** — central angle: `2*asin(sqrt(min(1,a)))`; `min(1,a)` avoids rounding errors.
- **return R * c** — great-circle distance in meters. Used when we don’t have an OSRM result (e.g. cross-block pairs when N > 100).

---

### `_locations_to_coords(locations)` (lines 36–39)
- **Input:** List of `(lat, lon)` tuples (our internal format).
- **Output:** OSRM-style string: `lon,lat;lon,lat;...` (semicolon-separated, longitude first).
- Used to build the path for both Table and Route API requests.

---

### `_cache_key(coords)` (lines 42–45)
- **Input:** The coordinates string (e.g. from `_locations_to_coords`).
- **Process:** SHA-256 hash of the string, take first 16 hex chars, form path `CACHE_DIR/<hash>.json`.
- **Purpose:** Unique cache file per set of locations so we can reuse Table API responses.

---

### `_ensure_cache_dir()` (lines 48–49)
- Creates `CACHE_DIR` if it doesn’t exist (`exist_ok=True` so no error if it already exists).

---

### `_fetch_table(coords, base)` (lines 52–56)
- **Purpose:** One Table API call; no cache.
- **url** — `{base}/table/v1/driving/{coords}?annotations=distance,duration` (coordinates URL-encoded).
- **Request** — GET with 120 s timeout.
- **Return:** Parsed JSON with `durations` (seconds) and `distances` (meters) matrices.

---

### `_fetch_or_cache(coords, base)` (lines 59–69)
- Ensures cache dir exists.
- **Cache path** from `_cache_key(coords)`.
- If that file exists: read and return its JSON (no network call).
- Otherwise: call `_fetch_table`, write result to the cache file, return the same data.
- So repeated runs with the same locations reuse cached Table responses.

---

### `get_osrm_time_distance_matrix(...)` (lines 72–157)

**Purpose:** Build N×N distance (meters) and time (seconds) matrices for `locations`, using OSRM when possible and batching when N > 100.

- **locations** — list of `(lat, lon)`; index 0 = depot, then orders.
- **base_url** — OSRM server base.
- **batch_size** — max locations per Table request (default 100).
- **use_cache** — whether to read/write cache.

**Returns:** `(distance_matrix_meters, time_matrix_seconds)` — each N×N, same order as `locations`.

**Logic:**

- **Lines 91–96:** Allocate N×N matrices (initialized to 0). If N==0, return them.
- **Lines 98–103:** Helper `do_request(indices)` — builds coords for those indices, then either `_fetch_or_cache` or `_fetch_table`.
- **Lines 105–118 — N ≤ batch_size:** One Table request for all indices. Fill `dist_m[i][j]` and `time_s[i][j]` from OSRM `distances` and `durations`; skip diagonal (i==j).
- **Lines 120–144 — N > batch_size (batched):** Loop over blocks of size `batch_size`. Skip blocks with fewer than 2 points (Table API needs at least 2). For each block, request Table for that block only and fill the corresponding N×N cells. This fills only **within-block** pairs.
- **Lines 146–156 — Cross-block pairs:** Any (i,j) still 0 (and i≠j) was not in the same block. Don’t call OSRM with 200 nodes. Instead: set distance from `_haversine_meters`, and time from `distance_m / 1000 / FALLBACK_SPEED_KMH * 3600` (seconds). So cross-block cells get straight-line distance and a constant-speed time estimate.

---

### `get_route_geometry(waypoints, base_url)` (lines 161–193)

**Purpose:** Get real-road polyline for an ordered sequence of waypoints (for drawing the route on a map).

- **waypoints** — list of `(lat, lon)` in visit order.
- **Returns:** List of `[lat, lon]` along the road, or `None` on failure or if waypoints has &lt; 2 points.

**Logic:**

- **Lines 174–175:** If empty or single point, return `None`.
- **Line 176:** Build OSRM coords string from waypoints.
- **Line 177:** URL for Route API with `overview=full&geometries=geojson` to get full geometry.
- **Lines 178–181:** GET request (60 s timeout), parse JSON.
- **Lines 182–185:** Take first route; if none, return `None`.
- **Lines 185–189:** Get `geometry`; if not a GeoJSON `LineString`, return `None`.
- **Lines 190–191:** GeoJSON uses `[lon, lat]`; we convert to `[lat, lon]` for Leaflet/our format.
- **Line 192:** Catch URL/HTTP/JSON/key/type/index errors and return `None` so the app doesn’t crash.

---

## Part 2: `src/solver.py`

This module builds the VRP data model from warehouse/orders/vehicles, creates the OR-Tools routing model (with capacity, time windows, optional time-window techniques), solves it, and extracts the solution (routes, times, loads).

---

### Module docstring & imports (lines 1–12)
- Docstring: VRP with OR-Tools; OSRM for distances/times; constraints: capacity, time windows, working hours.
- **routing_enums_pb2** — OR-Tools enums for first solution and metaheuristic.
- **pywrapcp** — OR-Tools routing model and solver.
- **get_osrm_time_distance_matrix** — from `osrm_client` to get real-road time/distance matrices.

---

### `create_data_model(warehouse, orders, vehicles, ...)` (lines 14–96)

**Purpose:** Turn business data (warehouse, orders, vehicles) into the exact structures OR-Tools and the rest of the pipeline need.

- **Lines 28–30:**  
  - `locations` = [depot location] + [each order’s location].  
  - `num_locations`, `num_vehicles` for sizes.

- **Lines 32–39:**  
  - Call OSRM to get distance (meters) and time (seconds) matrices for `locations`.  
  - Use given `osrm_base_url` or default, and `use_osrm_cache`.

- **Lines 40–48:**  
  - Convert to solver units:  
    - Distance: meters → “hundredths of km”: `int(m/10)`.  
    - Time: seconds → “hundredths of hour”: `int(s/36)` (1 h = 3600 s ⇒ 100 units).  
  - Set diagonal to 0 for both matrices.

- **Lines 50–51:**  
  - `demands`: depot 0, then each order’s demand (negative for delivery-only in this codebase).  
  - `vehicle_capacities`: list of capacities.

- **Lines 53–59:**  
  - `time_windows`: depot window from earliest vehicle start to latest vehicle end (in hundredths); then each order’s window, also in hundredths.

- **Lines 61–65:**  
  - `service_times`: 0 for depot, then each order’s service time in hundredths of hour.

- **Lines 62–65:**  
  - `vehicle_working_hours`: each vehicle’s (start, end) in hundredths of hour.

- **Lines 67–78:**  
  - Build `pickup_delivery_pairs`: for orders with `type` and `pair_id`, record pickup/delivery node indices (1-based in data, used with NodeToIndex later) so OR-Tools can enforce pickup-before-delivery.

- **Lines 66–72 (break parameters):** For each vehicle, optional `break_after_hours` and `break_duration_minutes` from the loaded vehicle data. `vehicle_break_after_hundredths` = break delay in hundredths of hour (e.g. 4.5 h → 450); `vehicle_break_duration_hundredths` = duration in hundredths of hour (e.g. 30 min → 50). These are passed in the data dict so the routing model can enforce one break per vehicle within the allowed window.

- **Lines 80–96:**  
  - Assemble and return the `data` dict: matrices, demands, capacities, depot index 0, time windows, service times, working hours, break params, locations, warehouse, orders, vehicles, pickup_delivery_pairs.

---

### `create_routing_model(data, ...)` (lines 98–261)

**Purpose:** Build the OR-Tools routing model (graph, dimensions, time windows, optional TW techniques) and search parameters.

- **Lines 110–116:**  
  - `tw_tech` — which time-window technique is on ("1", "2", "3", "12", "13" or none).  
  - **RoutingIndexManager:** number of nodes = matrix size, number of vehicles, depot node index.  
  - **RoutingModel:** created from that manager.

- **Lines 118–124:**  
  - **distance_callback(from_index, to_index):** maps routing indices to node indices, returns `distance_matrix[from_node][to_node]`.  
  - Register it as the transit callback and set it as the arc cost for all vehicles (so the solver minimizes total distance in solver units).

- **Lines 126–129:**  
  - If technique 2 or 12: set a **negative fixed cost** per vehicle (-5000) so the solver prefers using more vehicles (helps spread work and time windows).

- **Lines 131–135:**  
  - **demand_callback(from_index):** returns demand at the “from” node (unary = only depends on the node we leave).  
  - Register it for the capacity dimension.

- **Lines 136–166 — Capacity dimension:**  
  - **Pickup-delivery:** AddDimension with range `[-dimension_max, dimension_max]`; set start/end cumul to [0, capacity] so load can go up and down.  
  - **Delivery-only (all demands ≤ 0):** AddDimension(0, max_capacity); start cumul fixed to full (vehicle_capacity), end to 0 (empty).  
  - **Mixed/other:** AddDimensionWithVehicleCapacity with per-vehicle capacities, fix_start_cumul_to_zero=True (starts empty, pickup-style).

- **Lines 168–175:**  
  - If technique 3 or 13: **stops dimension** — callback returns 1 for each non-depot node, 0 for depot; add dimension with max 21 stops per vehicle so no route has more than 21 stops (helps time window compliance).

- **Lines 177–193:**  
  - **time_callback:** travel time (from time_matrix) + service time at “from” node, in hundredths of hour.  
  - Add Time dimension with large max capacity.  
  - Get the Time dimension handle.

- **Lines 195–219:**  
  - For each node’s time window:  
    - Depot (location_idx==0): if window is valid, set cumul range to that window.  
    - Orders: use a **flexible** range: original window ±20 minutes (in hundredths), clamped to global time and vehicle working hours. Set the cumul range to this flexible range. Then add **soft** bounds: if the original start/end is stricter than the flexible range, add a soft lower/upper with a penalty (100M for tech 1/12/13, else 1M). So the solver can use ±20 min slack but is penalized for missing the original window.

- **Lines 221–224:**  
  - For each vehicle: set Time dimension min at start = working_hours start, max at end = working_hours end (vehicles can’t leave before start or return after end).

- **Lines 226–232:**  
  - If there are pickup-delivery pairs, add each pair to the model so pickup is visited before delivery.

- **Lines 234–260 (break intervals):** For each vehicle that has both `break_after_hours` and `break_duration_minutes` (and duration > 0), the code builds a **FixedDurationIntervalVar**: the break can **start** between `shift_start` and `shift_end - break_duration` (all in hundredths of hour), with a fixed length. Two **constraints** apply: (1) the break starts at least `break_after` (e.g. 4.5 h) **after departure from the warehouse**: `biv.StartExpr() >= departure_cumul + after_h`; (2) the break **ends before return to the warehouse** (break during route, not after return): `biv.EndExpr() <= return_cumul`. The interval is registered on the Time dimension via `SetBreakIntervalsOfVehicle([biv], vehicle_id, node_visit_transits)`. The solver then schedules **one** break per vehicle so it does not overlap with any node visit. Break interval vars are stored in `data["_break_interval_vars"]` for solution extraction.

- **Lines 234–260 — Search parameters:**  
  - Default search parameters.  
  - If **num_nodes > 500:** Parallel Cheapest Insertion, Guided Local Search, 1200 s time limit, solution_limit=5.  
  - Else if **num_nodes > 200:** Same strategy and metaheuristic, 120 s limit.  
  - Else: Path Cheapest Arc, Guided Local Search, 30 s limit.  
  - Return routing, manager, search_parameters.

---

### `solve_vrp(data, routing, manager, search_parameters)` (lines 254–263)

- Prints that the solver is starting (and for large problems that it may take a while).  
- Calls `routing.SolveWithParameters(search_parameters)`.  
- For large problems, prints elapsed time.  
- Returns the solution object (or None if no solution).

---

### `extract_solution(data, routing, manager, solution)` (lines 266–371)

**Purpose:** Turn the OR-Tools solution into a simple structure: list of routes with stops, times, and loads for reporting/UI.

- **Lines 267–276:** If no solution, return None. Get Time and Capacity dimensions. Initialize totals, routes list, and `all_deliveries` (True if all demands ≤ 0).

- **Per vehicle (lines 278–361):**  
  - Start from `routing.Start(vehicle_id)`.  
  - Precompute **end_cumul** by walking the route until End; then **total_route_demand** = initial_load - end_cumul (for delivery: total units delivered on this route).  
  - **cumulative_delivered** = 0 for “remaining load” display.

- **While not at End (lines 298–330):**  
  - **node_index** = which node (0 = depot, 1..N = order).  
  - Arrival/departure from Time dimension cumul and service time (convert hundredths back to hours for display).  
  - Location name: “Warehouse” for 0, else “Delivery &lt;id&gt;” or “Order &lt;id&gt;”.  
  - **display_load:**  
    - For **delivery:** at depot show total_route_demand; at each order show total_route_demand minus cumulative delivered so far (after this stop), then add this stop’s demand to cumulative_delivered. So display goes from total demand down to 0.  
    - For **non-delivery:** use cumul + demand at node (or just cumul at depot).  
  - Append stop with location, node_index, arrival, departure, load.  
  - Advance index to next node; add distance and time for the arc to route_distance and route_time.

- **After the loop (lines 332–361):**  
  - Return time and end load (0 for delivery when back at depot).  
  - Append final “Warehouse” stop.  
  - Force **stops[0]["load"]** = total_route_demand (first stop = leaving warehouse with full route demand).  
  - Convert distance/time to km and hours.  
  - **capacity_used_pct:** for delivery use total_route_demand/capacity; otherwise (initial_load - current_load)/capacity.  
  - Append this route’s dict (vehicle_id, route, distance, time, load, capacity, capacity_used_pct, stops, return_time).

- **Lines 363–371:**  
  - Return solution summary: routes, total_distance, total_time, orders_served, total_orders, all_orders_served, average_utilization. **Note:** `route_time` (and thus `total_time`) is **driving time only** — sum of `time_matrix` entries along the route; it does not include service time, breaks, or wait time.

- **Break extraction (lines 380–436):** For each route, if the vehicle has a break interval var, the code reads the scheduled break from the solution (`biv.StartExpr()` and `biv.EndExpr()`). If the solver did not assign a valid break (e.g. 0/0 or invalid), a **fallback** is used: find the first gap in the route after **departure from warehouse + break_after** (using the first stop’s departure time) that is long enough for the break and does not overlap any stop. The break is then appended to `route_breaks` with `start`, `end`, and `duration_minutes` for reporting and HTML.

---

## How breaks work (OR-Tools)

Driver breaks are **optional** and configured per vehicle in the JSON: `break_after_hours` (e.g. 4.5) and `break_duration_minutes` (e.g. 30). They are **not** “max shift duration” or working-hours limits; those are handled by the working-hours constraint.

1. **Data:** `data_loader` passes through `break_after_hours` and `break_duration_minutes` from each vehicle. In `create_data_model`, these are converted to hundredths of hour and stored as `vehicle_break_after_hundredths` and `vehicle_break_duration_hundredths`.

2. **Model:** In `create_routing_model`, for each vehicle that has both values and duration > 0, a **FixedDurationIntervalVar** is created with earliest start = shift start and latest start = shift end − break_duration. Two **constraints** apply: (1) the break starts at least **break_after (e.g. 4.5 h) after departure from the warehouse**: `break_start >= departure_cumul + break_after`; (2) the break **ends before return to the warehouse** (break during the route, not after return): `break_end <= return_cumul`. So the break must occur between departure+break_after and return. The interval is attached to the **Time** dimension via `SetBreakIntervalsOfVehicle`. The solver schedules **exactly one** break per such vehicle so that it does not overlap any node visit.

3. **Solution:** In `extract_solution`, the scheduled break start/end are read from the break interval var. If the solver did not assign a valid break (e.g. 0/0), a **fallback** places the break in the first gap after **departure from warehouse + break_after** that fits the duration and does not overlap any stop; the fallback only adds the break if **end_h <= return_time** (break during route, not after return).

4. **Reporting:** Breaks appear in the HTML report (☕ Breaks section, timeline, route cards) and in the solution JSON; the console summary includes “Break Constraint: Satisfied / Violated / N/A”.

---

## Summary

- **osrm_client.py:** Fetches OSRM Table (time/distance matrices) with batching and cache; fills cross-block pairs with haversine + fallback speed; fetches Route geometry for map display.  
- **solver.py:** Builds data model and OR-Tools model (capacity, time, optional max stops and TW penalties), solves VRP, and extracts routes with times and “remaining load” that starts at total route demand and decreases to 0 for delivery routes.
