#!/usr/bin/env python3
"""
VROOM entry point: same data + OSRM matrices as OR-Tools, solve with VROOM, output separate JSON/HTML.

Loads real data, fetches OSRM distance/time matrices (create_data_model), builds VROOM input,
calls VROOM API, parses response to same solution_data shape, then formatter for compliance
and HTML report. Outputs: output/vroom_solution.json, output/solution_vroom_report.html.
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from data_loader import load_real_data, ValidationError
from solver import create_data_model
from vroom_solver import (
    solve_vroom_with_breaks,
    solve_vroom_batched,
    parse_vroom_output,
    VROOM_API_URL,
)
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
    """Run VRP solver using VROOM + same data and OSRM matrices as OR-Tools."""
    t_start_total = time.time()
    print("=" * 60)
    print("🚚 VRP SOLVER (VROOM) — Real data + OSRM (Bengaluru)")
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

    # Optional: limit size for faster VROOM solve (e.g. VROOM_MAX_ORDERS=100 VROOM_MAX_VEHICLES=10)
    max_orders = os.environ.get("VROOM_MAX_ORDERS")
    max_vehicles = os.environ.get("VROOM_MAX_VEHICLES")
    if max_orders is not None:
        try:
            n = int(max_orders)
            if n < len(orders):
                orders = orders[:n]
                print(f"      (limited to {len(orders)} orders by VROOM_MAX_ORDERS)")
        except ValueError:
            pass
    if max_vehicles is not None:
        try:
            n = int(max_vehicles)
            if n < len(vehicles):
                vehicles = vehicles[:n]
                print(f"      (limited to {len(vehicles)} vehicles by VROOM_MAX_VEHICLES)")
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

    print("\n[3/5] Solving VRP with VROOM...")
    n_ord, n_veh = len(data["orders"]), data["num_vehicles"]
    use_batch = (n_ord * n_veh > 5000) or os.environ.get("VROOM_USE_BATCH", "").strip().lower() in ("1", "true", "yes")
    vroom_url = os.environ.get("VROOM_API_URL", VROOM_API_URL)
    t0 = time.time()

    if use_batch:
        batch_orders = int(os.environ.get("VROOM_BATCH_ORDERS", "200"))
        batch_vehicles = int(os.environ.get("VROOM_BATCH_VEHICLES", "10"))
        n_batches = max((n_ord + batch_orders - 1) // batch_orders, (n_veh + batch_vehicles - 1) // batch_vehicles)
        print(f"      Batched: {n_ord} orders × {n_veh} vehicles in {n_batches} batch(es) (~{batch_orders} orders, ~{batch_vehicles} vehicles each)")
        solution_data, vroom_error = solve_vroom_batched(
            data, api_url=vroom_url, batch_orders=batch_orders, batch_vehicles=batch_vehicles
        )
    else:
        if n_ord * n_veh > 5000:
            timeout_s = os.environ.get("VROOM_TIMEOUT", "3600")
            print(f"      ({n_ord} orders × {n_veh} vehicles — may take 30+ min; waiting up to {timeout_s}s)")
        vroom_response, vroom_error = solve_vroom_with_breaks(data, api_url=vroom_url)
        solution_data = parse_vroom_output(vroom_response, data) if vroom_response else None

    t_solver = time.time() - t0

    if not solution_data:
        print("\n❌ VROOM returned no solution.")
        if vroom_error:
            print(f"   Error: {vroom_error}")
        print("   Check: 1) VROOM container running (docker ps)")
        print("          2) curl http://localhost:3000/ (or your VROOM_API_URL)")
        print(f"   Set VROOM_API_URL if needed (default {VROOM_API_URL})")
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
    solution_file = save_solution(data, solution_data, compliance, "output/vroom_solution.json")
    print(f"   💾 JSON: {solution_file}")

    try:
        html_file = generate_html_report(data, solution_data, compliance, "output/solution_vroom_report.html", solver_name="VROOM")
        print(f"   🌐 HTML: {html_file}")
    except Exception as e:
        print(f"   ⚠️  HTML failed: {e}")

    try:
        map_file = generate_route_map(data, solution_data, "output/route_map_vroom.png")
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
    print(f"   VROOM solve:      {t_solver:.2f} s")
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
