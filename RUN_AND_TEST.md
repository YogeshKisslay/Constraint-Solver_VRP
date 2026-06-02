# How to Run and Test

## Do you need Docker?

**Yes, for the full solver.** The app uses **OSRM** for real road distances and travel times. OSRM must be running on port 5000. The practical way to run OSRM locally is **Docker**.

- **With Docker**: You run an OSRM backend in a container (see below).
- **Without Docker**: You’d have to build OSRM from source and prepare a map yourself, which is more work.
- **Using a hosted OSRM**: If you have a Table API endpoint elsewhere, set `OSRM_BASE_URL` and you don’t need local Docker.

---

## 1. Prerequisites

| Requirement | Purpose |
|-------------|---------|
| **Python 3.7+** | Run the solver and data script |
| **pip** | Install Python packages |
| **Docker** | Run OSRM (required for local road distances/times) |

---

## 2. Install Python dependencies

From the project root:

```bash
pip install -r requirements.txt
```

Or with `pip3`:

```bash
pip3 install -r requirements.txt
```

This installs `ortools` (required) and optionally `tabulate` and `matplotlib` for tables and map output.

---

## 3. Generate input data

```bash
python3 dataa.py
```

This creates `data/bengaluru_realistic_vrp.json` (warehouse, orders, vehicles). Time windows are 2–4 hours wide, starting between 7:00 and 15:00, ending by 18:00. Run once or when you want new data.

---

## 4. Run OSRM (required for the solver)

The solver calls OSRM’s **Table API** at `http://localhost:5000`. You need an OSRM backend serving that port.

### Option A: Docker (recommended)

1. **Install Docker**  
   [Install Docker Desktop](https://docs.docker.com/get-docker/) (or Docker Engine on Linux).

2. **Prepare a map**  
   Use a small region for fast setup, or India/Karnataka for Bengaluru. **Tip:** Store the map in a folder under Documents (e.g. `~/Documents/OSRM-Bengaluru`) so it is not cleared on reboot — `/tmp` is cleared when you shut down.

   **Quick test (small region, e.g. Monaco):**
   ```bash
   cd /tmp
   wget http://download.geofabrik.de/europe/monaco-latest.osm.pbf
   ```

   **For Bengaluru** use an India extract, e.g.:
   ```bash
   mkdir -p ~/Documents/OSRM-Bengaluru && cd ~/Documents/OSRM-Bengaluru
   wget http://download.geofabrik.de/asia/india-latest.osm.pbf
   ```
   (File is large; use Karnataka or a custom extract if you prefer. Rename to `bengaluru.osm.pbf` if you want the exact commands below to match.)

3. **Extract, partition, customize** (use the same file name as above):

   ```bash
   docker run -t -v $(pwd):/data ghcr.io/project-osrm/osrm-backend osrm-extract -p /opt/car.lua /data/monaco-latest.osm.pbf
   docker run -t -v $(pwd):/data ghcr.io/project-osrm/osrm-backend osrm-partition /data/monaco-latest.osrm
   docker run -t -v $(pwd):/data ghcr.io/project-osrm/osrm-backend osrm-customize /data/monaco-latest.osrm
   ```

   For India, replace `monaco-latest` with `india-latest` in those commands.

4. **Start OSRM on port 5000**:

   **If you use the Bengaluru map in Documents** (recommended — folder is not cleared on reboot):
   ```bash
   docker run -t -i -p 5000:5000 -v "$HOME/Documents/OSRM-Bengaluru:/data" ghcr.io/project-osrm/osrm-backend osrm-routed --algorithm mld /data/bengaluru.osrm
   ```

   **If you prepared a map in the current directory** (e.g. after `cd /tmp` or another folder):
   ```bash
   docker run -t -i -p 5000:5000 -v $(pwd):/data ghcr.io/project-osrm/osrm-backend osrm-routed --algorithm mld /data/monaco-latest.osrm
   ```
   Use your actual .osrm base name (e.g. `india-latest` or `bengaluru`) instead of `monaco-latest` if you prepared India/Bengaluru. Leave this terminal open while you run the solver.

### Option B: Hosted OSRM

If you have a Table API base URL (e.g. `https://your-osrm.example.com`), set:

```bash
export OSRM_BASE_URL=https://your-osrm.example.com
```

No local Docker needed. The client uses `/table/v1/driving/...?annotations=distance,duration`.

---

## 5. Run the solver

With OSRM running (and the same machine if using localhost):

```bash
python3 main.py
```

Steps the app runs:

1. Load `data/bengaluru_realistic_vrp.json` (or `VRP_DATA`)
2. Validate warehouse, orders, vehicles
3. Fetch distance/time matrices from OSRM (cached under `cache/osrm/`)
4. Solve with OR-Tools
5. Enrich routes with real-road geometry via OSRM Route API (for map)
6. Write `output/solution.json`, `output/solution_report.html`, `output/route_map.png`
7. Print **timing** for load, OSRM, solver, extract, geometry, outputs, and total

If the data file is missing, you’ll see:

```text
❌ Data file not found: data/bengaluru_realistic_vrp.json
   Generate it with: python dataa.py
```

If OSRM isn’t reachable:

```text
❌ OSRM or data model failed: ...
   Ensure OSRM is running: docker run -p 5000:5000 ...
```

---

## 6. Test that it worked

1. **Exit code**  
   The script should finish with exit code 0 and a line like `✅ Done.`

2. **Outputs**
   - `output/solution.json` — routes, times, loads (machine-readable).
   - `output/solution_report.html` — open in a browser for a readable report and map (real roads, sequence numbers, hover order info).
   - `output/route_map.png` — route map (if matplotlib is installed).

3. **Timing** — At the end of the run you should see a **TIMING** block with Load data, OSRM matrices, Solver, Extract solution, Route geometry, Write outputs, and Total (in seconds).

4. **Quick checks**
   ```bash
   python3 dataa.py                    # regenerates data, no errors
   python3 main.py                      # completes and prints "Done"
   ls -la output/solution_report.html   # file exists
   open output/solution_report.html    # macOS; on Linux: xdg-open
   ```

5. **Using another data file**
   ```bash
   export VRP_DATA=data/my_custom.json
   python3 main.py
   ```

---

## Summary

| Step | Command / action |
|------|-------------------|
| 1. Install Python deps | `pip3 install -r requirements.txt` |
| 2. Generate data | `python3 dataa.py` |
| 3. Run OSRM | Docker (or set `OSRM_BASE_URL` to a hosted Table API) |
| 4. Run solver | `python3 main.py` |
| 5. Inspect results | `output/solution_report.html`, `output/solution.json` |

**Docker** is needed only to run OSRM locally. If you use a remote OSRM Table API, set `OSRM_BASE_URL` and you can skip Docker.
