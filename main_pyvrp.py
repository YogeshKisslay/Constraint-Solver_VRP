#!/usr/bin/env python3
"""
PyVRP entry point: same data + OSRM matrices as OR-Tools/VROOM, solve with PyVRP (in-process), output JSON/HTML.

Loads real data, fetches OSRM distance/time matrices (create_data_model), solves with PyVRP,
then formatter for compliance and HTML report. Outputs: output/pyvrp_solution.json, output/solution_pyvrp_report.html.
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from data_loader import load_real_data, ValidationError
from solver import create_data_model
from pyvrp_solver import solve_pyvrp, PYVRP_AVAILABLE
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
    """Run VRP solver using PyVRP + same data and OSRM matrices as OR-Tools."""
    t_start_total = time.time()
    print("=" * 60)
    print("🚚 VRP SOLVER (PyVRP) — Real data + OSRM (Bengaluru)")
    print("=" * 60)

    data_file = os.environ.get("VRP_DATA", "data/bengaluru_realistic_vrp.json")
    if not os.path.isfile(data_file):
        print(f"\n❌ Data file not found: {data_file}")
        print("   Generate it with: python dataa.py")
        print("   Or set VRP_DATA to your JSON path.")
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

    max_orders = os.environ.get("PYVRP_MAX_ORDERS")
    max_vehicles = os.environ.get("PYVRP_MAX_VEHICLES")
    if max_orders is not None:
        try:
            n = int(max_orders)
            if n < len(orders):
                orders = orders[:n]
                print(f"      (limited to {len(orders)} orders by PYVRP_MAX_ORDERS)")
        except ValueError:
            pass
    if max_vehicles is not None:
        try:
            n = int(max_vehicles)
            if n < len(vehicles):
                vehicles = vehicles[:n]
                print(f"      (limited to {len(vehicles)} vehicles by PYVRP_MAX_VEHICLES)")
        except ValueError:
            pass

    print("\n[2/5] Fetching OSRM distance & time matrices...")
    t0 = time.time()
    try:
        data = create_data_model(warehouse, orders, vehicles)
    except Exception as e:
        print(f"   ❌ OSRM or data model failed: {e}")
        print("   Ensure OSRM is running: docker run -p 5000:5000 ...")
        return
    t_osrm = time.time() - t0
    print(f"      ✓ {len(data['distance_matrix'])} locations")

    print("\n[3/5] Solving VRP with PyVRP (in-process)...")
    if not PYVRP_AVAILABLE:
        print("   ❌ PyVRP not installed. Install with: pip install pyvrp")
        return
    t0 = time.time()
    solution_data, pyvrp_error = solve_pyvrp(data)
    t_solver = time.time() - t0

    if not solution_data:
        print("\n❌ PyVRP returned no solution.")
        if pyvrp_error:
            print(f"   Error: {pyvrp_error}")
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
    print("   Writing files...")
    solution_file = save_solution(data, solution_data, compliance, "output/pyvrp_solution.json")
    print(f"   💾 JSON: {solution_file}")

    try:
        html_file = generate_html_report(
            data, solution_data, compliance,
            "output/solution_pyvrp_report.html",
            solver_name="PyVRP",
        )
        print(f"   🌐 HTML: {html_file}")
    except Exception as e:
        print(f"   ⚠️  HTML failed: {e}")

    try:
        map_file = generate_route_map(data, solution_data, "output/route_map_pyvrp.png")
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
    print(f"   OSRM matrices:   {t_osrm:.2f} s")
    print(f"   PyVRP solve:      {t_solver:.2f} s")
    print(f"   Extract solution: {t_extract:.2f} s")
    print(f"   Route geometry:   {t_geometry:.2f} s")
    print(f"   Write outputs:    {t_output:.2f} s")
    print(f"   ─────────────────────────")
    print(f"   Total:           {t_total:.2f} s")
    print("=" * 60)
    print("✅ Done.")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
