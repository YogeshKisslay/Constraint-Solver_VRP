#!/usr/bin/env python3
"""
Main entry point for VRP Solver

Loads real data from data/bengaluru_realistic_vrp.json, uses OSRM for travel times/distances,
solves with OR-Tools, and outputs JSON/HTML/route map.
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from data_loader import load_real_data, ValidationError
from solver import create_data_model, create_routing_model, solve_vrp, extract_solution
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
    """Run VRP solver using real Bengaluru data and OSRM."""
    t_start_total = time.time()
    print("=" * 60)
    print("🚚 VRP SOLVER — Real data + OSRM (Bengaluru)")
    print("=" * 60)

    data_file = os.environ.get("VRP_DATA", "data/bengaluru_realistic_vrp.json")
    if not os.path.isfile(data_file):
        print(f"\n❌ Data file not found: {data_file}")
        print("   Generate it with: python dataa.py")
        print("   Or set VRP_DATA to your JSON path.")
        return

    # Load real data (validates lat/lon, capacity, working hours, time windows)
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

    # Create data model (calls OSRM for distance/time matrices; no hardcoded speed)
    print("\n[2/5] Fetching OSRM distance & time matrices...")
    t0 = time.time()
    try:
        data = create_data_model(warehouse, orders, vehicles)
    except Exception as e:
        print(f"   ❌ OSRM or data model failed: {e}")
        print("   Ensure OSRM is running: docker run -p 5000:5000 osrm/osrm-backend ...")
        return
    t_osrm = time.time() - t0
    print(f"      ✓ {len(data['distance_matrix'])} locations")

    # Solve (default: Tech 3 for time-window compliance; override with VRP_TW_TECHNIQUE=0|1|2|3|12|13)
    tw_technique = os.environ.get("VRP_TW_TECHNIQUE", "3").strip()
    if tw_technique in ("1", "2", "3", "12", "13"):
        print(f"\n[3/5] Solving VRP (time-window technique {tw_technique})...")
    elif tw_technique == "0":
        print("\n[3/5] Solving VRP (baseline, no time-window technique)...")
    else:
        print("\n[3/5] Solving VRP (default: Tech 3, max 25 stops per vehicle)...")
    allow_partial_solution = False
    routing, manager, search_parameters = create_routing_model(
        data, allow_partial_solution=allow_partial_solution,
        tw_compliance_technique=tw_technique if tw_technique != "0" else "",
    )
    t0 = time.time()
    solution = solve_vrp(data, routing, manager, search_parameters)
    t_solver = time.time() - t0

    if not solution:
        print("\n❌ No solution found!")
        return
    print("      ✓ Solution found!")

    # Extract and report
    print("\n[4/5] Extracting solution...")
    t0 = time.time()
    solution_data = extract_solution(data, routing, manager, solution)
    compliance = check_constraint_compliance(data, solution_data)
    print_solution(data, solution_data, compliance, show_detailed_routes=True)

    t_extract = time.time() - t0

    # Enrich routes with OSRM real-road geometry for map visualization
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

    # Outputs
    print("\n[5/5] Writing outputs...")
    t0 = time.time()
    os.makedirs("output", exist_ok=True)
    solution_file = save_solution(data, solution_data, compliance, "output/solution.json")
    print(f"   💾 JSON: {solution_file}")

    try:
        html_file = generate_html_report(data, solution_data, compliance, "output/solution_report.html")
        print(f"   🌐 HTML: {html_file}")
    except Exception as e:
        print(f"   ⚠️  HTML failed: {e}")

    try:
        map_file = generate_route_map(data, solution_data, "output/route_map.png")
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
    print(f"   Solver:           {t_solver:.2f} s")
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
