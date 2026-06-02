#!/usr/bin/env python3
"""
Timefold entry point: same data + OSRM matrices as OR-Tools/VROOM/PyVRP, solve with Timefold (in-process), output JSON/HTML.

Requires: timefold package (pip install timefold), Python >= 3.10, Java Runtime (e.g. OpenJDK 17).
Outputs: output/timefold_solution.json, output/solution_timefold_report.html
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from data_loader import load_real_data, ValidationError
from solver import create_data_model
from timefold_solver import solve_timefold, TIMEFOLD_AVAILABLE
from osrm_client import get_route_geometry, OSRM_BASE
from formatter import (
    check_constraint_compliance,
    print_solution,
    save_solution,
    generate_html_report,
    generate_route_map,
    print_solution_table,
)


def main():
    t_start_total = time.time()
    print("=" * 60)
    print("🚚 VRP SOLVER (Timefold) — Real data + OSRM (Bengaluru)")
    print("=" * 60)

    data_file = os.environ.get("VRP_DATA", "data/bengaluru_realistic_vrp.json")
    if not os.path.isfile(data_file):
        print(f"\n❌ Data file not found: {data_file}")
        print("   Generate it with: python dataa.py")
        return

    print("\n[1/5] Loading real data...")
    t0 = time.time()
    try:
        warehouse, orders, vehicles = load_real_data(data_file)
    except ValidationError as e:
        print(f"   ❌ Validation failed: {e}")
        return
    except FileNotFoundError:
        print(f"   ❌ File not found: {data_file}")
        return
    t_load = time.time() - t0
    print(f"      ✓ Warehouse: {warehouse.get('name', 'Depot')} at ({warehouse['location'][0]:.4f}, {warehouse['location'][1]:.4f})")
    print(f"      ✓ Orders: {len(orders)} | Vehicles: {len(vehicles)}")

    # Allow limiting problem size via env vars (useful for testing Timefold on large datasets)
    for env_var, label, collection in [
        ("TIMEFOLD_MAX_ORDERS", "orders", orders),
        ("TIMEFOLD_MAX_VEHICLES", "vehicles", vehicles),
    ]:
        val = os.environ.get(env_var)
        if val:
            try:
                n = int(val)
                if n < len(collection):
                    del collection[n:]
                    print(f"      (limited to {len(collection)} {label} by {env_var})")
            except ValueError:
                pass

    print("\n[2/5] Fetching OSRM distance & time matrices...")
    t0 = time.time()
    try:
        data = create_data_model(warehouse, orders, vehicles)
    except Exception as e:
        print(f"   ❌ OSRM or data model failed: {e}")
        print("   Ensure OSRM is running on port 5000.")
        return
    t_osrm = time.time() - t0
    print(f"      ✓ {len(data['distance_matrix'])} locations")

    print("\n[3/5] Solving VRP with Timefold (in-process)...")
    if not TIMEFOLD_AVAILABLE:
        print("   ❌ Timefold not installed.")
        print("      pip install timefold  (requires Python >= 3.10 and a Java Runtime)")
        print("      Java: brew install openjdk  OR  https://adoptium.net")
        return
    t0 = time.time()
    solution_data, error = solve_timefold(data)
    t_solver = time.time() - t0

    if not solution_data:
        print("\n❌ Timefold returned no solution.")
        if error:
            print(f"   Error: {error}")
        return
    print("      ✓ Solution found!")

    print("\n[4/5] Extracting solution and checking compliance...")
    t0 = time.time()
    compliance = check_constraint_compliance(data, solution_data)
    print_solution(data, solution_data, compliance, show_detailed_routes=True)
    t_extract = time.time() - t0

    print("\n[5/5] Enriching routes with OSRM geometry and writing outputs...")
    t0 = time.time()
    try:
        locations = data.get("locations") or []
        if locations:
            for route in solution_data.get("routes") or []:
                waypoints = [tuple(locations[s["node_index"]]) for s in route.get("stops") or []]
                geo = get_route_geometry(waypoints, base_url=OSRM_BASE)
                if geo:
                    route["geometry"] = geo
    except Exception:
        pass
    t_geometry = time.time() - t0

    t0 = time.time()
    os.makedirs("output", exist_ok=True)
    solution_file = save_solution(data, solution_data, compliance, "output/timefold_solution.json")
    print(f"   💾 JSON: {solution_file}")

    try:
        html_file = generate_html_report(
            data, solution_data, compliance,
            "output/solution_timefold_report.html",
            solver_name="Timefold",
        )
        print(f"   🌐 HTML: {html_file}")
    except Exception as e:
        print(f"   ⚠️  HTML failed: {e}")

    try:
        map_file = generate_route_map(data, solution_data, "output/route_map_timefold.png")
        if map_file:
            print(f"   🗺️  Map: {map_file}")
    except Exception as e:
        print(f"   ⚠️  Map skipped: {e}")

    try:
        print_solution_table(data, solution_data, compliance)
    except Exception:
        pass
    t_output = time.time() - t0
    t_total = time.time() - t_start_total

    print("\n" + "=" * 60)
    print("⏱️  TIMING")
    print("=" * 60)
    print(f"   Load data:        {t_load:.2f} s")
    print(f"   OSRM matrices:    {t_osrm:.2f} s")
    print(f"   Timefold solve:   {t_solver:.2f} s")
    print(f"   Extract solution: {t_extract:.2f} s")
    print(f"   Route geometry:   {t_geometry:.2f} s")
    print(f"   Write outputs:    {t_output:.2f} s")
    print(f"   ─────────────────────────")
    print(f"   Total:            {t_total:.2f} s")
    print("=" * 60)
    print("✅ Done.")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
