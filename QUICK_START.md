# 🚀 Quick Start Guide

For **full run-and-test steps** (what to install, Docker/OSRM setup, how to test), see **[RUN_AND_TEST.md](RUN_AND_TEST.md)**.

## How It Works Now

### 1. Generate real Bengaluru data (once)

```bash
python dataa.py
```

Creates `data/bengaluru_realistic_vrp.json` with warehouse (lat/lon), orders (time windows 2–4 h, start 7:00–15:00, end by 18:00), and vehicles.

### 2. Run OSRM (required)

Have an OSRM Table service on port 5000, e.g.:

```text
http://localhost:5000/table/v1/driving/{lon,lat;...}?annotations=distance,duration
```

Use your own OSRM setup or Docker; set `OSRM_BASE_URL` if host/port differs.

### 3. Run the solver

```bash
python main.py
```

`main.py` will:
1. Load data from `data/bengaluru_realistic_vrp.json` (or `VRP_DATA`)
2. Validate lat/lon, capacity, working hours, time windows
3. Fetch OSRM distance & time matrices (batched, cached under `cache/osrm/`)
4. Solve with OR-Tools (capacity, time windows, working hours)
5. Enrich routes with real-road geometry (OSRM Route API) for the map
6. Write `output/solution.json`, `output/solution_report.html`, `output/route_map.png`
7. Print **timing** (load, OSRM, solver, extract, geometry, outputs, total)

## File Structure

```
Contraint-SolverVRP/
├── main.py              ← RUN THIS (after dataa.py and OSRM)
├── dataa.py             ← Run once to generate data/bengaluru_realistic_vrp.json
├── src/
│   ├── data_loader.py   (Load & validate real JSON)
│   ├── osrm_client.py   (OSRM Table API — distance/time)
│   ├── solver.py        (OR-Tools + OSRM)
│   └── formatter.py     (Output formatting, HTML, map)
├── data/
│   └── bengaluru_realistic_vrp.json
├── output/
│   ├── solution.json
│   ├── solution_report.html   ← Open in browser
│   └── route_map.png
└── cache/osrm/          (OSRM cache, created on run)
```

## What Each File Does

### `main.py`
- Loads real data via `data_loader.load_real_data()`
- Builds model using OSRM matrices from `osrm_client`
- Solves with `solver`, formats with `formatter`

### `src/data_loader.py`
- `load_real_data(filename)` — Load and validate warehouse, orders, vehicles from JSON

### `src/osrm_client.py`
- `get_osrm_time_distance_matrix(locations)` — Real road distance (m) and time (s) from OSRM

### `src/solver.py`
- Creates OR-Tools model from OSRM matrices (no Euclidean, no hardcoded speed)
- Capacity, time windows, working hours

### `src/formatter.py`
- Solution display, JSON/HTML/map output (map axes: Latitude / Longitude)

## Viewing Results

- **`output/solution.json`** — Machine-readable solution
- **`output/solution_report.html`** — HTML report (open in browser)
- **`output/route_map.png`** — Route map (Longitude / Latitude)

```bash
open output/solution_report.html   # macOS
```

## Summary

1. `python dataa.py` → generate `data/bengaluru_realistic_vrp.json`
2. Start OSRM on port 5000
3. `python main.py` → load, OSRM, solve, output
