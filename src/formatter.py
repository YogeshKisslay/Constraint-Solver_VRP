"""
Output Formatter for VRP Solutions

Formats solutions in a manager-friendly, readable format.
"""

import json
import os
from datetime import datetime
try:
    from tabulate import tabulate
    TABULATE_AVAILABLE = True
except ImportError:
    TABULATE_AVAILABLE = False

try:
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False


def format_time(decimal_hours):
    """
    Convert decimal hours to readable format.
    
    Args:
        decimal_hours: Time in decimal hours (e.g., 16.5)
    
    Returns:
        String in format "HH:MM" (e.g., "16:30")
    """
    hours = int(decimal_hours)
    minutes = int((decimal_hours - hours) * 60)
    return f"{hours:02d}:{minutes:02d}"


def check_constraint_compliance(data, solution_data):
    """
    Check if all constraints are satisfied.
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
    
    Returns:
        Dictionary with constraint compliance status
    """
    compliance = {
        "capacity": True,
        "time_windows": True,
        "working_hours": True,
        "breaks": True,
        "breaks_required": False,
        "all_satisfied": True,
        "time_window_compliance_rate": 0.0,
        "total_orders_checked": 0,
        "orders_within_window": 0
    }
    
    if not solution_data:
        compliance["all_satisfied"] = False
        return compliance
    
    # Check if any vehicle has break params (then we require break compliance)
    vehicles = data.get("vehicles") or []
    for v in vehicles:
        if v.get("break_after_hours") is not None and v.get("break_duration_minutes") is not None and v.get("break_duration_minutes", 0) > 0:
            compliance["breaks_required"] = True
            break
    
    tolerance = 0.05  # for capacity and working_hours (strict)
    # ±X min tolerance for "compliant" = within original window ± X min (reporting only)
    tw_tolerance_min = 20
    tw_tolerance = tw_tolerance_min / 60.0  # in hours
    total_orders = 0
    orders_within_window = 0

    for route in solution_data["routes"]:
        vehicle_id = route["vehicle_id"] - 1
        working_hours = data["vehicle_working_hours"][vehicle_id]

        if route["load"] > data["vehicle_capacities"][vehicle_id] + tolerance:
            compliance["capacity"] = False

        for stop in route["stops"]:
            if stop["location"] != "Warehouse":
                try:
                    order_id = int(stop["location"].split()[-1])
                    order = data["orders"][order_id - 1]
                    tw_start, tw_end = order["time_window"]
                    total_orders += 1

                    # Check if arrival is within the ORIGINAL time window ± tw_tolerance
                    # "Compliant" = within original window ± X min (e.g. ±15 min)
                    arrival = stop.get("arrival", stop.get("departure", 0))

                    if tw_start - tw_tolerance <= arrival <= tw_end + tw_tolerance:
                        orders_within_window += 1
                    elif stop["departure"] > tw_end + tw_tolerance:
                        compliance["time_windows"] = False
                except (ValueError, IndexError):
                    pass

        if route["return_time"] > working_hours[1] + tolerance:
            compliance["working_hours"] = False
        
        # Break constraint: if vehicle has break params, route must have a valid break (duration > 0) that doesn't overlap any stop
        if compliance["breaks_required"] and vehicle_id < len(vehicles):
            v = vehicles[vehicle_id]
            if v.get("break_after_hours") is not None and v.get("break_duration_minutes") and v.get("break_duration_minutes", 0) > 0:
                route_breaks = [b for b in route.get("breaks", []) if b.get("duration_minutes", 0) > 0]
                if not route_breaks:
                    compliance["breaks"] = False
                else:
                    for b in route_breaks:
                        b_start, b_end = b["start"], b["end"]
                        for stop in route.get("stops", []):
                            if stop.get("node_index") == -1 or (isinstance(stop.get("location"), str) and "Break" in (stop.get("location") or "")):
                                continue
                            s_start = stop.get("arrival", 0)
                            s_end = stop.get("departure", stop.get("arrival", 0))
                            if b_start < s_end and b_end > s_start:
                                compliance["breaks"] = False
                                break
    
    # Calculate compliance rate
    compliance["total_orders_checked"] = total_orders
    compliance["orders_within_window"] = orders_within_window
    if total_orders > 0:
        compliance["time_window_compliance_rate"] = (orders_within_window / total_orders) * 100
    else:
        compliance["time_window_compliance_rate"] = 100.0
    
    # Time windows are satisfied if 90-95% are within window (or higher)
    # Target is 90-95%, but higher is acceptable
    target_min = 90.0
    if compliance["time_window_compliance_rate"] < target_min:
        compliance["time_windows"] = False
    
    compliance["all_satisfied"] = (
        compliance["capacity"] and
        compliance["time_windows"] and
        compliance["working_hours"] and
        (compliance["breaks"] if compliance["breaks_required"] else True)
    )
    
    return compliance


def print_solution(data, solution_data, compliance, show_detailed_routes=True):
    """
    Print solution in manager-friendly format.
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
        compliance: Constraint compliance dictionary
        show_detailed_routes: Whether to show detailed route information
    """
    if not solution_data:
        print("\n" + "=" * 60)
        print("❌ No feasible solution found.")
        print("=" * 60)
        print("\nTry one of the following:")
        print("- Increase vehicle capacity")
        print("- Extend working hours")
        print("- Relax time windows")
        print("- Add more vehicles\n")
        return
    
    print("\n" + "=" * 60)
    print("LOGISTICS ROUTE OPTIMIZATION SOLUTION")
    print("=" * 60)
    
    # Problem summary
    print("\n📊 PROBLEM SUMMARY:")
    print(f"   Warehouse: {data['warehouse']['location']}")
    print(f"   Orders: {len(data['orders'])}")
    print(f"   Vehicles: {data['num_vehicles']}")
    total_demand = sum(abs(order["demand"]) for order in data["orders"])
    print(f"   Total Demand: {total_demand} units")
    
    # Vehicle routes
    for route in solution_data["routes"]:
        print("\n" + "-" * 60)
        print(f"🚚 VEHICLE {route['vehicle_id']}")
        print("-" * 60)
        
        # Route path
        route_str = " → ".join(route["route"])
        print(f"Route: {route_str}")
        
        # Detailed stops
        if show_detailed_routes and route["stops"] and len(route["stops"]) > 2:
            print("\nDetailed Stops:")
            for stop in route["stops"][1:-1]:  # Skip first and last warehouse
                arrival_str = format_time(stop["arrival"])
                departure_str = format_time(stop["departure"])
                
                # Get order details
                if stop["location"] != "Warehouse":
                    order_id = int(stop["location"].split()[-1])
                    order = data["orders"][order_id - 1]
                    tw_start = format_time(order["time_window"][0])
                    tw_end = format_time(order["time_window"][1])
                    location = order["location"]
                    print(f"  {stop['location']:12s} | Location: Lat {location[0]:.4f}, Lon {location[1]:.4f}")
                    print(f"                 | Arrival: {arrival_str} | Departure: {departure_str}")
                    print(f"                 | Time Window: {tw_start} - {tw_end} | Remaining Load: {stop['load']} units")
        
        # Metrics
        print("\nMetrics:")
        print(f"   Distance: {route['distance']:.1f} km")
        print(f"   Time: {route['time']:.1f} hours")
        print(f"   Capacity Used: {route['load']} / {route['capacity']} ({route['capacity_used_pct']:.1f}%) - Delivered {route['load']} units")
        print(f"   Time Window Compliance: {'✓' if compliance['time_windows'] else '✗'}")
        return_time_str = format_time(route["return_time"])
        print(f"   Working Hours Compliance: {'✓' if compliance['working_hours'] else '✗'} Returned at {return_time_str}")
    
    # Solution summary
    print("\n" + "-" * 60)
    print("📈 SOLUTION SUMMARY:")
    print("-" * 60)
    print(f"   Total Distance: {solution_data['total_distance']:.1f} km")
    print(f"   Total Time: {solution_data['total_time']:.1f} hours")
    print(f"   Orders Served: {solution_data['orders_served']} / {solution_data['total_orders']} {'✓' if solution_data['all_orders_served'] else '✗'}")
    print(f"   Average Vehicle Utilization: {solution_data['average_utilization']:.1f}%")
    compliance_rate = compliance.get('time_window_compliance_rate', 0)
    orders_within = compliance.get('orders_within_window', 0)
    total_checked = compliance.get('total_orders_checked', 0)
    print(f"   Time Window Compliance: {compliance_rate:.1f}% ({orders_within}/{total_checked} orders within window)")
    if compliance.get("breaks_required"):
        print(f"   Break Constraint: {'✓ Satisfied' if compliance.get('breaks', True) else '✗ Violated'}")
    else:
        print(f"   Break Constraint: N/A (no breaks required)")
    print(f"   All Constraints Satisfied: {'✓ Yes' if compliance['all_satisfied'] else '✗ No'}")
    
    print("\n" + "=" * 60 + "\n")


def save_solution(data, solution_data, compliance, filename="output/solution.json"):
    """
    Save solution to JSON file.
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
        compliance: Constraint compliance dictionary
        filename: Output filename
    """
    # Create a copy of solution_data with readable time formats
    solution_with_readable_times = json.loads(json.dumps(solution_data))  # Deep copy
    
    # Add readable time format to stops
    for route in solution_with_readable_times["routes"]:
        for stop in route["stops"]:
            # Add readable time format alongside decimal hours
            stop["arrival_readable"] = format_time(stop["arrival"])
            stop["departure_readable"] = format_time(stop["departure"])
        # Add readable return time
        route["return_time_readable"] = format_time(route["return_time"])
    
    output = {
        "solved_at": datetime.now().isoformat(),
        "problem": {
            "warehouse": data["warehouse"],
            "num_orders": len(data["orders"]),
            "num_vehicles": data["num_vehicles"],
            "total_demand": sum(abs(o["demand"]) for o in data["orders"])
        },
        "solution": solution_with_readable_times,
        "compliance": compliance,
        "note": "Times are stored in decimal hours (e.g., 10.94 = 10:56). Readable format also provided (HH:MM)."
    }
    
    with open(filename, 'w') as f:
        json.dump(output, f, indent=2)
    
    return filename


def generate_html_report(data, solution_data, compliance, filename="output/solution_report.html", solver_name="OR-Tools"):
    """
    Generate a beautiful HTML report with tables and styling.
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
        compliance: Constraint compliance dictionary
        filename: Output HTML filename
        solver_name: Solver name for footer (e.g. "OR-Tools" or "VROOM")
    """
    # Ensure readable times and inject break pseudo-stops for timeline/report
    solution_with_times = json.loads(json.dumps(solution_data))  # Deep copy
    for route in solution_with_times["routes"]:
        route.setdefault("breaks", [])
        # Only inject breaks with duration > 0 (skip 0-min breaks from solver)
        breaks_valid = [b for b in route["breaks"] if b.get("duration_minutes", 0) > 0]
        if breaks_valid:
            all_events = list(route["stops"])
            for b in breaks_valid:
                all_events.append({
                    "location": f"Break ({b['duration_minutes']} min)",
                    "arrival": b["start"],
                    "departure": b["end"],
                    "node_index": -1,
                    "load": 0,
                })
            all_events.sort(key=lambda s: (s["arrival"], s.get("departure", s["arrival"])))
            route["stops"] = all_events
        for stop in route["stops"]:
            if "arrival_readable" not in stop:
                stop["arrival_readable"] = format_time(stop["arrival"])
            if "departure_readable" not in stop:
                stop["departure_readable"] = format_time(stop["departure"])
        if "return_time_readable" not in route:
            route["return_time_readable"] = format_time(route["return_time"])
    order_sequence = {}
    order_vehicle = {}
    for r in solution_with_times["routes"]:
        seq = 0
        for s in r["stops"]:
            if s.get("location") == "Warehouse" or (isinstance(s.get("location"), str) and "Break" in s.get("location", "")):
                continue
            parts = str(s.get("location", "")).split()
            if parts:
                try:
                    oid = int(parts[-1])
                    seq += 1
                    order_sequence[oid] = seq
                    order_vehicle[oid] = r["vehicle_id"]
                except (ValueError, IndexError):
                    pass

    # Build mapData as Python dict then JSON to avoid f-string nesting issues
    map_data_routes = []
    for r in solution_with_times["routes"]:
        stops_data = []
        for s in r["stops"]:
            arr = s.get("arrival_readable") or format_time(s.get("arrival", 0))
            dep = s.get("departure_readable") or format_time(s.get("departure", 0))
            stops_data.append({
                "location": s.get("location", ""),
                "node_index": s.get("node_index", 0),
                "arrival": arr if isinstance(arr, str) else format_time(arr),
                "departure": dep if isinstance(dep, str) else format_time(dep),
                "load": s.get("load", 0),
            })
        map_data_routes.append({
            "vehicle_id": r["vehicle_id"],
            "distance": r["distance"],
            "time": r["time"],
            "capacity_used_pct": r["capacity_used_pct"],
            "stops": stops_data,
            "breaks": r.get("breaks", []),
            "geometry": r.get("geometry"),
        })
    map_data_json = json.dumps({
        "warehouse": data["warehouse"]["location"],
        "orders": [{"id": o["id"], "location": o["location"], "demand": o["demand"]} for o in data["orders"]],
        "routes": map_data_routes,
        "order_sequence": order_sequence,
        "order_vehicle": order_vehicle,
    })

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>VRP Solution Report</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}
        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            padding: 20px;
            color: #333;
        }}
        .container {{
            max-width: 1600px;
            margin: 0 auto;
            background: white;
            border-radius: 10px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            overflow: hidden;
        }}
        .header {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px;
            text-align: center;
        }}
        .header h1 {{
            font-size: 2.5em;
            margin-bottom: 10px;
        }}
        .header p {{
            font-size: 1.1em;
            opacity: 0.9;
        }}
        .content {{
            padding: 30px;
        }}
        .section {{
            margin-bottom: 40px;
        }}
        .section-title {{
            font-size: 1.8em;
            color: #667eea;
            margin-bottom: 20px;
            padding-bottom: 10px;
            border-bottom: 3px solid #667eea;
        }}
        .summary-cards {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }}
        .card {{
            background: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
            padding: 20px;
            border-radius: 8px;
            text-align: center;
            box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        }}
        .card-value {{
            font-size: 2em;
            font-weight: bold;
            color: #667eea;
            margin: 10px 0;
        }}
        .card-label {{
            color: #666;
            font-size: 0.9em;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 20px 0;
            background: white;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
        }}
        th {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 15px;
            text-align: left;
            font-weight: 600;
        }}
        td {{
            padding: 12px 15px;
            border-bottom: 1px solid #eee;
        }}
        tr:hover {{
            background-color: #f5f7fa;
        }}
        .route-section {{
            background: #f8f9fa;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            border-left: 5px solid #667eea;
        }}
        .route-header {{
            font-size: 1.5em;
            color: #667eea;
            margin-bottom: 15px;
        }}
        .metrics {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 15px;
            margin-top: 15px;
        }}
        .metric {{
            background: white;
            padding: 15px;
            border-radius: 5px;
            text-align: center;
        }}
        .metric-value {{
            font-size: 1.5em;
            font-weight: bold;
            color: #667eea;
        }}
        .metric-label {{
            color: #666;
            font-size: 0.85em;
            margin-top: 5px;
        }}
        .status-badge {{
            display: inline-block;
            padding: 5px 15px;
            border-radius: 20px;
            font-weight: bold;
            font-size: 0.9em;
        }}
        .status-success {{
            background: #d4edda;
            color: #155724;
        }}
        .status-danger {{
            background: #f8d7da;
            color: #721c24;
        }}
        .compliance-section {{
            background: #e8f5e9;
            padding: 20px;
            border-radius: 8px;
            margin-top: 20px;
        }}
        .footer {{
            text-align: center;
            padding: 20px;
            color: #666;
            font-size: 0.9em;
            background: #f8f9fa;
        }}
        .break-row {{
            background: #e3f2fd !important;
            color: #1565c0;
        }}
        .break-row td {{
            font-style: italic;
            border-left: 3px solid #1976d2;
        }}
        .breaks-box {{
            background: #e8f5e9;
            border: 1px solid #81c784;
            border-radius: 8px;
            padding: 12px 16px;
            margin: 12px 0;
        }}
        .breaks-box strong {{
            color: #2e7d32;
        }}
        .breaks-box ul {{
            margin: 8px 0 0 20px;
            padding: 0;
        }}
        .breaks-box li {{
            margin: 4px 0;
        }}
        /* Split Panel Layout */
        .split-panel {{
            display: flex;
            gap: 20px;
            margin: 20px 0;
            min-height: 800px;
        }}
        .map-panel {{
            flex: 1.2;
            display: flex;
            flex-direction: column;
        }}
        .details-panel {{
            flex: 0.8;
            display: flex;
            flex-direction: column;
            background: #f8f9fa;
            border-radius: 8px;
            padding: 20px;
            overflow-y: auto;
            max-height: 800px;
        }}
        .details-panel-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            padding-bottom: 15px;
            border-bottom: 2px solid #667eea;
        }}
        .details-panel-title {{
            font-size: 1.5em;
            color: #667eea;
            font-weight: bold;
        }}
        .search-filter-container {{
            margin-bottom: 20px;
            display: flex;
            gap: 10px;
            flex-wrap: wrap;
        }}
        .search-box {{
            flex: 1;
            min-width: 200px;
            padding: 12px 15px;
            border: 2px solid #e0e0e0;
            border-radius: 8px;
            font-size: 14px;
            transition: border-color 0.3s;
        }}
        .search-box:focus {{
            outline: none;
            border-color: #667eea;
        }}
        .filter-select {{
            padding: 12px 15px;
            border: 2px solid #e0e0e0;
            border-radius: 8px;
            font-size: 14px;
            background: white;
            cursor: pointer;
            transition: border-color 0.3s;
        }}
        .filter-select:focus {{
            outline: none;
            border-color: #667eea;
        }}
        .route-list {{
            display: flex;
            flex-direction: column;
            gap: 15px;
        }}
        .route-card {{
            background: white;
            border-radius: 8px;
            padding: 15px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            cursor: pointer;
            transition: all 0.3s;
            border-left: 4px solid #667eea;
        }}
        .route-card:hover {{
            box-shadow: 0 4px 8px rgba(0,0,0,0.15);
            transform: translateY(-2px);
        }}
        .route-card.active {{
            border-left-color: #764ba2;
            background: #f0f4ff;
        }}
        .route-card-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 10px;
        }}
        .route-card-title {{
            font-size: 1.2em;
            font-weight: bold;
            color: #667eea;
        }}
        .route-card-metrics {{
            display: flex;
            gap: 15px;
            font-size: 0.9em;
            color: #666;
        }}
        .route-card-metric {{
            display: flex;
            align-items: center;
            gap: 5px;
        }}
        .route-card-details {{
            display: none;
            margin-top: 15px;
            padding-top: 15px;
            border-top: 1px solid #e0e0e0;
        }}
        .route-card.expanded .route-card-details {{
            display: block;
        }}
        .route-card-toggle {{
            background: none;
            border: none;
            color: #667eea;
            cursor: pointer;
            font-size: 1.2em;
            padding: 5px;
        }}
        .route-card-toggle:hover {{
            color: #764ba2;
        }}
        .map-container {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            margin: 20px 0;
            flex: 1;
            display: flex;
            flex-direction: column;
        }}
        .map-legend {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
            gap: 10px;
            margin-top: 15px;
            padding: 15px;
            background: #f8f9fa;
            border-radius: 5px;
            max-height: 200px;
            overflow-y: auto;
        }}
        .legend-item {{
            display: flex;
            align-items: center;
            gap: 10px;
        }}
        .legend-color {{
            width: 30px;
            height: 20px;
            border-radius: 3px;
            border: 1px solid #ccc;
        }}
        .legend-text {{
            font-size: 0.9em;
            color: #666;
        }}
        .chart-container {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            margin: 20px 0;
            position: relative;
            height: 300px;
        }}
        .chart-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 20px;
            margin: 20px 0;
        }}
        /* Enhanced Tooltips */
        .tooltip {{
            position: absolute;
            background: rgba(0, 0, 0, 0.9);
            color: white;
            padding: 12px 15px;
            border-radius: 8px;
            font-size: 13px;
            pointer-events: none;
            z-index: 1000;
            box-shadow: 0 4px 12px rgba(0,0,0,0.3);
            max-width: 300px;
            line-height: 1.6;
        }}
        .tooltip-title {{
            font-weight: bold;
            margin-bottom: 5px;
            color: #fff;
            border-bottom: 1px solid rgba(255,255,255,0.3);
            padding-bottom: 5px;
        }}
        .tooltip-content {{
            font-size: 12px;
            opacity: 0.95;
        }}
        .tooltip-row {{
            display: flex;
            justify-content: space-between;
            margin: 3px 0;
        }}
        .tooltip-label {{
            font-weight: 600;
            margin-right: 10px;
        }}
        /* Export/Print Buttons */
        .action-buttons {{
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
            flex-wrap: wrap;
        }}
        .action-btn {{
            padding: 12px 24px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            border-radius: 8px;
            font-weight: bold;
            cursor: pointer;
            transition: all 0.3s;
            box-shadow: 0 2px 4px rgba(0,0,0,0.2);
        }}
        .action-btn:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 8px rgba(0,0,0,0.3);
        }}
        .action-btn:active {{
            transform: translateY(0);
        }}
        /* Print Styles */
        @media print {{
            body {{
                background: white;
                padding: 0;
            }}
            .container {{
                box-shadow: none;
            }}
            .zoom-controls, .action-buttons, .route-selector {{
                display: none;
            }}
            .split-panel {{
                display: block;
            }}
            .details-panel {{
                max-height: none;
                overflow: visible;
            }}
        }}
        /* Responsive Design */
        @media (max-width: 1200px) {{
            .split-panel {{
                flex-direction: column;
            }}
            .map-panel, .details-panel {{
                flex: 1;
            }}
            .details-panel {{
                max-height: 500px;
            }}
        }}
        .timeline-container {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            margin: 20px 0;
            overflow-x: auto;
            overflow-y: auto;
            max-height: 800px;
        }}
        .timeline-wrapper {{
            min-width: 1000px;
            position: relative;
            height: {max(len(solution_with_times['routes']) * 50 + 120, 200)}px;
            padding-bottom: 20px;
        }}
        .timeline-axis {{
            position: absolute;
            left: 120px;
            right: 20px;
            height: 3px;
            background: #333;
            top: 50px;
            z-index: 1;
        }}
        .timeline-vehicle {{
            position: absolute;
            left: 0;
            width: 100%;
            height: 45px;
            border-bottom: 1px solid #e0e0e0;
        }}
        .timeline-label {{
            position: absolute;
            left: 0;
            width: 110px;
            font-weight: bold;
            color: #667eea;
            text-align: right;
            padding-right: 10px;
            font-size: 13px;
            top: 12px;
        }}
        .timeline-bar {{
            position: absolute;
            height: 25px;
            border-radius: 4px;
            opacity: 0.85;
            cursor: pointer;
            transition: all 0.3s;
            border: 1px solid rgba(0,0,0,0.1);
            top: 10px;
        }}
        .timeline-bar:hover {{
            opacity: 1;
            z-index: 10;
            transform: scaleY(1.2);
            box-shadow: 0 2px 8px rgba(0,0,0,0.3);
        }}
        .timeline-stop {{
            position: absolute;
            width: 10px;
            height: 10px;
            background: #333;
            border-radius: 50%;
            border: 2px solid white;
            transform: translate(-50%, -50%);
            top: 22px;
            z-index: 5;
            box-shadow: 0 1px 3px rgba(0,0,0,0.3);
        }}
        .timeline-stop:hover {{
            width: 14px;
            height: 14px;
            z-index: 15;
        }}
        .map-route-highlight {{
            stroke-width: 5 !important;
            opacity: 1 !important;
            filter: drop-shadow(0 0 8px currentColor);
        }}
        .map-route-dimmed {{
            opacity: 0.2 !important;
        }}
        .route-selector {{
            display: flex;
            gap: 10px;
            margin-bottom: 15px;
            flex-wrap: wrap;
            padding: 10px;
            background: #f8f9fa;
            border-radius: 5px;
        }}
        .route-btn {{
            padding: 8px 16px;
            border: 2px solid #667eea;
            background: white;
            color: #667eea;
            border-radius: 5px;
            cursor: pointer;
            font-weight: bold;
            transition: all 0.3s;
        }}
        .route-btn:hover {{
            background: #667eea;
            color: white;
        }}
        .route-btn.active {{
            background: #667eea;
            color: white;
        }}
        .load-chart-container {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            margin: 20px 0;
        }}
    </style>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
    <script>
        // Ensure Chart.js is loaded before proceeding
        window.chartJsReady = false;
        if (typeof Chart !== 'undefined') {{
            window.chartJsReady = true;
        }} else {{
            window.addEventListener('load', function() {{
                if (typeof Chart !== 'undefined') {{
                    window.chartJsReady = true;
                }}
            }});
        }}
    </script>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🚚 Vehicle Routing Problem Solution</h1>
            <p>Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        </div>
        
        <div class="content">
            <div id="reportLoading" style="padding:16px;margin-bottom:20px;background:#e3f2fd;border-radius:8px;color:#1565c0;font-weight:500;">⏳ Loading map and charts…</div>
            <!-- Problem Summary -->
            <div class="section">
                <h2 class="section-title">📊 Problem Summary</h2>
                <div class="summary-cards">
                    <div class="card">
                        <div class="card-label">Orders</div>
                        <div class="card-value">{len(data['orders'])}</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Vehicles</div>
                        <div class="card-value">{data['num_vehicles']}</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Total Demand</div>
                        <div class="card-value">{sum(abs(o['demand']) for o in data['orders'])}</div>
                        <div class="card-label">units</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Warehouse</div>
                        <div class="card-value">Lat {data['warehouse']['location'][0]:.4f}, Lon {data['warehouse']['location'][1]:.4f}</div>
                    </div>
                </div>
            </div>
            
            <!-- Charts Section -->
            <div class="section">
                <h2 class="section-title">📊 Performance Charts</h2>
                <div class="chart-grid">
                    <div class="chart-container">
                        <canvas id="distanceChart"></canvas>
                    </div>
                    <div class="chart-container">
                        <canvas id="timeChart"></canvas>
                    </div>
                    <div class="chart-container">
                        <canvas id="utilizationChart"></canvas>
                    </div>
                </div>
            </div>
            
            <!-- Interactive Route Map with Split Panel -->
            <div class="section">
                <h2 class="section-title">🗺️ Interactive Route Map</h2>
                <div class="action-buttons">
                    <button class="action-btn" onclick="exportToPDF()">📄 Export PDF</button>
                    <button class="action-btn" onclick="window.print()">🖨️ Print</button>
                    <button class="action-btn" onclick="exportToJSON()">💾 Export JSON</button>
                </div>
                <div class="split-panel">
                    <!-- Map Panel -->
                    <div class="map-panel">
                        <div class="route-selector">
                            <button class="route-btn active" onclick="highlightRoute('all')">All Routes</button>
"""
    
    # Add route buttons for each vehicle
    for route in solution_with_times["routes"]:
        html_content += f"""
                            <button class="route-btn" onclick="highlightRoute({route['vehicle_id']})">Vehicle {route['vehicle_id']}</button>
"""
    
    html_content += """
                        </div>
                        <div class="map-container">
                            <div id="leafletMap" style="width:100%; height:520px; border-radius:8px; margin-bottom:10px;"></div>
                            <div class="map-legend" id="mapLegend">
                                <!-- Legend will be generated by JavaScript -->
                            </div>
                        </div>
                    </div>
                    
                    <!-- Details Panel -->
                    <div class="details-panel">
                        <div class="details-panel-header">
                            <div class="details-panel-title">Route Details</div>
                        </div>
                        <div class="search-filter-container">
                            <input type="text" class="search-box" id="routeSearch" placeholder="🔍 Search routes, orders, vehicles..." onkeyup="filterRoutes()">
                            <select class="filter-select" id="vehicleFilter" onchange="filterRoutes()">
                                <option value="all">All Vehicles</option>
"""
    
    # Add vehicle filter options
    for route in solution_with_times["routes"]:
        html_content += f"""
                                <option value="{route['vehicle_id']}">Vehicle {route['vehicle_id']}</option>
"""
    
    html_content += """
                            </select>
                        </div>
                        <div class="route-list" id="routeList">
                            <!-- Route cards will be generated by JavaScript -->
                        </div>
                    </div>
                </div>
            </div>
            
            <!-- Routes -->
            <div class="section">
                <h2 class="section-title">🚚 Vehicle Route Details</h2>
"""
    
    # Add route details
    for route in solution_with_times["routes"]:
        route_html = f"""
                <div class="route-section">
                    <div class="route-header">🚚 Vehicle {route['vehicle_id']}</div>
                    <p><strong>Route:</strong> {' → '.join(route['route'])}</p>
                    
                    <table>
                        <thead>
                            <tr>
                                <th>Stop</th>
                                <th>Location</th>
                                <th>Arrival</th>
                                <th>Departure</th>
                                <th>Remaining Load</th>
                                <th>Time Window</th>
                            </tr>
                        </thead>
                        <tbody>
"""
        for stop in route["stops"]:
            if stop["location"] == "Warehouse":
                location_str = f"({data['warehouse']['location'][0]}, {data['warehouse']['location'][1]})"
                tw_str = "—"
                is_break_row = False
            elif stop.get("node_index") == -1 or (isinstance(stop.get("location"), str) and "Break" in stop.get("location", "")):
                location_str = "—"
                tw_str = "—"
                is_break_row = True
            else:
                order_id = int(stop["location"].split()[-1])
                order = data["orders"][order_id - 1]
                location_str = f"({order['location'][0]:.2f}, {order['location'][1]:.2f})"
                tw_start = format_time(order["time_window"][0])
                tw_end = format_time(order["time_window"][1])
                tw_str = f"{tw_start} - {tw_end}"
                is_break_row = False
            arr = stop.get("arrival_readable") or format_time(stop.get("arrival", 0))
            dep = stop.get("departure_readable") or format_time(stop.get("departure", 0))
            route_html += f"""
                            <tr class="{'break-row' if is_break_row else ''}">
                                <td><strong>{stop['location']}</strong></td>
                                <td>{location_str}</td>
                                <td>{arr}</td>
                                <td>{dep}</td>
                                <td>{stop.get('load', 0)} units</td>
                                <td>{tw_str}</td>
                            </tr>
"""
        breaks_to_show = [b for b in route.get("breaks", []) if b.get("duration_minutes", 0) > 0]
        if breaks_to_show:
            route_html += """
                        </tbody>
                    </table>
                    <div class="breaks-box">
                        <strong>☕ Driver breaks (scheduled)</strong>
                        <p style="margin: 6px 0 0 0; font-size: 0.9em; color: #2e7d32;">Break periods are included in the route timeline above and in the timeline chart below (blue segments).</p>
                        <ul>
"""
            for b in breaks_to_show:
                route_html += f"""                            <li>{format_time(b['start'])} – {format_time(b['end'])} ({b['duration_minutes']} min)</li>
"""
            route_html += """                        </ul>
                    </div>
"""
        else:
            route_html += """
                        </tbody>
                    </table>
"""
        route_html += """
                    <div class="metrics">
                        <div class="metric">
                            <div class="metric-value">{:.1f} km</div>
                            <div class="metric-label">Distance</div>
                        </div>
                        <div class="metric">
                            <div class="metric-value">{:.1f} hrs</div>
                            <div class="metric-label">Time</div>
                        </div>
                        <div class="metric">
                            <div class="metric-value">{:.1f}%</div>
                            <div class="metric-label">Capacity Used</div>
                        </div>
                        <div class="metric">
                            <div class="metric-value">{}</div>
                            <div class="metric-label">Return Time</div>
                        </div>
                    </div>
                </div>
""".format(
            route['distance'],
            route['time'],
            route['capacity_used_pct'],
            route.get('return_time_readable') or format_time(route.get('return_time', 0))
        )
        html_content += route_html
    
    # Timeline Section
    html_content += """
            <!-- Timeline Visualization -->
            <div class="section">
                <h2 class="section-title">⏱️ Route Timeline</h2>
                <p class="timeline-legend" style="margin-bottom: 12px; font-size: 0.95em; color: #555;">
                    <span style="display: inline-block; margin-right: 16px;"><span style="display: inline-block; width: 20px; height: 12px; background: #4ECDC4; border-radius: 3px; vertical-align: middle;"></span> Travel</span>
                    <span><span style="display: inline-block; width: 20px; height: 12px; background: #1976d2; border-radius: 3px; vertical-align: middle;"></span> Driver breaks</span>
                </p>
                <div class="timeline-container">
                    <div class="timeline-wrapper" id="timelineWrapper">
                        <div class="timeline-axis"></div>
                    </div>
                </div>
            </div>
            
            <!-- Load Visualization -->
            <div class="section">
                <h2 class="section-title">📦 Load Over Time</h2>
                <div class="load-chart-container">
                    <canvas id="loadChart"></canvas>
                </div>
            </div>
"""
    
    # Solution Summary
    html_content += f"""
            <!-- Solution Summary -->
            <div class="section">
                <h2 class="section-title">📈 Solution Summary</h2>
                <div class="summary-cards">
                    <div class="card">
                        <div class="card-label">Total Distance</div>
                        <div class="card-value">{solution_data['total_distance']:.1f} km</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Total Time</div>
                        <div class="card-value">{solution_data['total_time']:.1f} hrs</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Orders Served</div>
                        <div class="card-value">{solution_data['orders_served']}/{solution_data['total_orders']}</div>
                    </div>
                    <div class="card">
                        <div class="card-label">Avg Utilization</div>
                        <div class="card-value">{solution_data['average_utilization']:.1f}%</div>
                    </div>
                </div>
            </div>
            
            <!-- Compliance -->
            <div class="compliance-section">
                <h2 class="section-title">✅ Constraint Compliance</h2>
                <table>
                    <tr>
                        <td><strong>Capacity Constraint</strong></td>
                        <td><span class="status-badge {'status-success' if compliance['capacity'] else 'status-danger'}">
                            {'✓ Satisfied' if compliance['capacity'] else '✗ Violated'}
                        </span></td>
                    </tr>
                    <tr>
                        <td><strong>Time Windows</strong></td>
                        <td><span class="status-badge {'status-success' if compliance['time_windows'] else 'status-danger'}">
                            {'✓ Satisfied' if compliance['time_windows'] else '✗ Violated'}
                        </span>
                        <span style="margin-left: 10px; color: #666; font-size: 0.9em;">
                            ({compliance.get('time_window_compliance_rate', 0):.1f}% - {compliance.get('orders_within_window', 0)}/{compliance.get('total_orders_checked', 0)} orders)
                        </span></td>
                    </tr>
                    <tr>
                        <td><strong>Working Hours</strong></td>
                        <td><span class="status-badge {'status-success' if compliance['working_hours'] else 'status-danger'}">
                            {'✓ Satisfied' if compliance['working_hours'] else '✗ Violated'}
                        </span></td>
                    </tr>
                    <tr>
                        <td><strong>Break Constraint</strong></td>
                        <td><span class="status-badge {'status-success' if compliance.get('breaks', True) else 'status-danger'}">
                            {'✓ Satisfied' if compliance.get('breaks', True) else '✗ Violated'}
                        </span>
                        <span style="margin-left: 10px; color: #666; font-size: 0.9em;">
                            {f"(required: each vehicle with break params has a non-overlapping break)" if compliance.get('breaks_required') else "(N/A – no breaks required)"}
                        </span></td>
                    </tr>
                    <tr>
                        <td><strong>Overall Status</strong></td>
                        <td><span class="status-badge {'status-success' if compliance['all_satisfied'] else 'status-danger'}">
                            {'✓ All Constraints Satisfied' if compliance['all_satisfied'] else '✗ Some Constraints Violated'}
                        </span></td>
                    </tr>
                </table>
            </div>
        </div>
        
        <div class="footer">
            <p>Generated by VRP Solver with {solver_name}</p>
        </div>
    </div>
    
    <script>
        // Route map data (injected from server to avoid f-string nesting)
        const mapData = {map_data_json};
        
        // Colors for vehicles
        const vehicleColors = ['#FF6B6B', '#4ECDC4', '#45B7D1', '#FFA07A', '#98D8C8', '#F7DC6F', '#BB8FCE', '#85C1E2'];
        
        // Leaflet OSM map
        let leafletMap = null;
        let leafletRouteLayers = [];
        let leafletOrderLayers = [];
        let leafletSequenceLayer = null;
        function initLeafletMap() {{
            const el = document.getElementById('leafletMap');
            if (!el || !mapData || !mapData.warehouse) return;
            const [whLat, whLon] = mapData.warehouse;
            leafletMap = L.map('leafletMap').setView([whLat, whLon], 12);
            L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{ attribution: '© OpenStreetMap contributors' }}).addTo(leafletMap);
            L.marker([whLat, whLon]).addTo(leafletMap).bindPopup('<b>Warehouse</b>');
            leafletSequenceLayer = L.layerGroup().addTo(leafletMap);
            const os = mapData.order_sequence || {{}};
            const ov = mapData.order_vehicle || {{}};
            // Show all served orders (in a route) so per-vehicle view shows full sequence
            const ordersToShow = mapData.orders.filter(o => ov[o.id] != null);
            ordersToShow.forEach(o => {{
                const layer = L.circleMarker([o.location[0], o.location[1]], {{ radius: 6, fillColor: '#666', color: '#fff', weight: 1, fillOpacity: 0.8 }}).addTo(leafletMap).bindTooltip('Order ' + o.id, {{ permanent: false, direction: 'top', className: 'order-tooltip' }}).bindPopup('Order ' + o.id);
                leafletOrderLayers.push({{ orderId: o.id, layer: layer, vehicleId: ov[o.id], seq: os[o.id] }});
            }});
            // When many orders, only first maxOrderMarkers are drawn for performance
            mapData.routes.forEach((route, idx) => {{
                let coords = [];
                if (route.geometry && Array.isArray(route.geometry) && route.geometry.length >= 2) {{
                    coords = route.geometry.map(c => Array.isArray(c) ? [c[0], c[1]] : [c.lat ?? c[0], c.lng ?? c[1]]);
                }} else {{
                    route.stops.forEach(stop => {{
                        if (stop.location === 'Warehouse') coords.push([whLat, whLon]);
                        else {{
                            const parts = stop.location.split(' ');
                            const orderId = parts.length >= 2 ? parseInt(parts[parts.length - 1], 10) : null;
                            const ord = mapData.orders.find(o => o.id === orderId);
                            if (ord) coords.push([ord.location[0], ord.location[1]]);
                        }}
                    }});
                }}
                if (coords.length >= 2) {{
                    const color = vehicleColors[idx % vehicleColors.length];
                    const borderLayer = L.polyline(coords, {{ color: 'black', weight: 7, opacity: 0.85 }}).addTo(leafletMap);
                    const lineLayer = L.polyline(coords, {{ color: color, weight: 4, opacity: 0.9 }}).addTo(leafletMap);
                    const arrowMarkers = [];
                    const step = coords.length > 40 ? Math.max(1, Math.floor((coords.length - 1) / 20)) : 1;
                    for (let i = 0; i < coords.length - 1; i += step) {{
                        const [lat1, lon1] = coords[i];
                        const [lat2, lon2] = coords[i + 1];
                        const midLat = (lat1 + lat2) / 2, midLon = (lon1 + lon2) / 2;
                        const angleDeg = Math.atan2(lat2 - lat1, (lon2 - lon1) * Math.cos(lat1 * Math.PI / 180)) * 180 / Math.PI;
                        const m = L.marker([midLat, midLon], {{ icon: L.divIcon({{ html: '<div style="color:#000;font-size:12px;line-height:1;transform:rotate(' + angleDeg + 'deg)">▶</div>', className: 'route-arrow-icon', iconSize: [12, 12], iconAnchor: [6, 6] }}), opacity: 0.9 }}).addTo(leafletMap);
                        m._vehicleId = route.vehicle_id;
                        arrowMarkers.push(m);
                    }}
                    lineLayer._vehicleId = route.vehicle_id;
                    borderLayer._vehicleId = route.vehicle_id;
                    leafletRouteLayers.push({{ vehicleId: route.vehicle_id, border: borderLayer, line: lineLayer, arrows: arrowMarkers }});
                }}
            }});
            const allPoints = [[whLat, whLon], ...mapData.orders.map(o => [o.location[0], o.location[1]])];
            if (allPoints.length > 1) leafletMap.fitBounds(allPoints, {{ padding: [40, 40] }});
        }}
        
        // Calculate bounds for all content or specific vehicle route (used for Leaflet fitBounds)
        function calculateBounds(vehicleId = null) {{
            const allCoords = [mapData.warehouse];
            
            if (vehicleId && vehicleId !== 'all') {{
                // Calculate bounds for specific vehicle route
                const route = mapData.routes.find(r => r.vehicle_id === vehicleId);
                if (route && route.stops) {{
                    route.stops.forEach(stop => {{
                        if (stop.location === 'Warehouse') {{
                            allCoords.push(mapData.warehouse);
                        }} else {{
                            const orderId = parseInt(stop.location.split(' ')[1]);
                            const order = mapData.orders.find(o => o.id === orderId);
                            if (order) {{
                                allCoords.push(order.location);
                            }}
                        }}
                    }});
                }}
            }} else {{
                // Calculate bounds for all content
                mapData.orders.forEach(order => allCoords.push(order.location));
            }}
            
            if (allCoords.length === 0) return null;
            // location = [latitude, longitude]; x = longitude, y = latitude
            const lons = allCoords.map(c => c[1]), lats = allCoords.map(c => c[0]);
            const minLon = Math.min(...lons), maxLon = Math.max(...lons);
            const minLat = Math.min(...lats), maxLat = Math.max(...lats);
            const pad = Math.max((maxLon - minLon) * 0.1, (maxLat - minLat) * 0.1, 0.01);
            return {{
                minX: minLon - pad, maxX: maxLon + pad, minY: minLat - pad, maxY: maxLat + pad,
                width: maxLon - minLon + 2 * pad, height: maxLat - minLat + 2 * pad,
                centerX: (minLon + maxLon) / 2, centerY: (minLat + maxLat) / 2
            }};
        }}
        
        // Build legend (Vehicle colors, Warehouse, Orders)
        function initLegend() {{
            const legend = document.getElementById('mapLegend');
            if (!legend) return;
            if (!mapData || !mapData.routes) return;
            
            // Create legend
            mapData.routes.forEach((route, idx) => {{
                const legendItem = document.createElement('div');
                legendItem.className = 'legend-item';
                const color = vehicleColors[idx % vehicleColors.length];
                legendItem.innerHTML = '<div class="legend-color" style="background-color: ' + color + '"></div><span class="legend-text">Vehicle ' + route.vehicle_id + '</span>';
                legend.appendChild(legendItem);
            }});
            
            // Add warehouse to legend
            const whLegend = document.createElement('div');
            whLegend.className = 'legend-item';
            whLegend.innerHTML = '<div class="legend-color" style="background-color: #FF0000; border: 2px solid #000;"></div><span class="legend-text">Warehouse</span>';
            legend.appendChild(whLegend);
            
            const orderLegend = document.createElement('div');
            orderLegend.className = 'legend-item';
            orderLegend.innerHTML = '<div class="legend-color" style="background-color: #666; border-radius: 50%;"></div><span class="legend-text">Orders</span>';
            legend.appendChild(orderLegend);
            const axisLegend = document.createElement('div');
            axisLegend.className = 'legend-item';
            axisLegend.style.gridColumn = '1 / -1';
            axisLegend.innerHTML = '<span class="legend-text" style="font-size: 11px;">Axes: Latitude / Longitude</span>';
            legend.appendChild(axisLegend);
        }}
        
        // Chart instances (so we can update when vehicle filter changes)
        let chartInstances = {{ distance: null, time: null, utilization: null, load: null }};
        
        // Defer heavy init so page stays responsive (avoids "Page Unresponsive" with large reports)
        function runHeavyInit() {{
            if (typeof mapData === 'undefined') {{
                document.body.insertAdjacentHTML('beforeend', '<p style="padding:20px;color:red;">Report data could not be loaded.</p>');
                return;
            }}
            try {{ initLegend(); }} catch (e) {{ console.error('Legend:', e); }}
            try {{ createRouteCards(); }} catch (e) {{ console.error('Route cards:', e); }}
            // Run map, charts, timeline in sequence with yields so browser can stay responsive
            function step1() {{
                try {{
                    if (typeof L !== 'undefined') initLeafletMap();
                    else console.warn('Leaflet not loaded - map unavailable.');
                }} catch (e) {{ console.error('Leaflet map:', e); }}
                setTimeout(step2, 0);
            }}
            function step2() {{
                if (typeof Chart !== 'undefined') {{
                    try {{ initCharts(); initLoadChart(); }} catch (e) {{ console.error('Charts:', e); }}
                }} else {{ setTimeout(step2, 50); return; }}
                setTimeout(step3, 0);
            }}
            function step3() {{
                try {{ initTimeline(); }} catch (e) {{ console.error('Timeline:', e); }}
                var loadingEl = document.getElementById('reportLoading');
                if (loadingEl) loadingEl.style.display = 'none';
            }}
            setTimeout(step1, 0);
        }}
        
        window.addEventListener('DOMContentLoaded', function() {{
            setTimeout(runHeavyInit, 10);
        }});
        
        // Route highlighting function
        function highlightRoute(vehicleId) {{
            if (vehicleId !== 'all' && (typeof vehicleId !== 'number' || isNaN(vehicleId))) vehicleId = 'all';
            document.querySelectorAll('.route-btn').forEach(btn => btn.classList.remove('active'));
            if (event && event.target) event.target.classList.add('active');
            
            const bounds = calculateBounds(vehicleId === 'all' ? null : vehicleId);
            
            try {{
                if (leafletMap && leafletRouteLayers && leafletRouteLayers.length) {{
                    leafletRouteLayers.forEach(item => {{
                        const vid = item.vehicleId != null ? item.vehicleId : item._vehicleId;
                        const match = vehicleId === 'all' || vid === vehicleId;
                        const op = match ? 0.9 : 0.15;
                        const opBorder = match ? 0.85 : 0.12;
                        if (item.border) {{ item.border.setStyle({{ opacity: opBorder, weight: match ? 7 : 1 }}); }}
                        if (item.line) {{ item.line.setStyle({{ opacity: op, weight: match ? 5 : 1 }}); }}
                        if (item.arrows) {{ item.arrows.forEach(a => {{ a.setOpacity(match ? 0.9 : 0.1); }}); }}
                        if (item.setStyle) {{ item.setStyle({{ opacity: op, weight: match ? 5 : 1 }}); }}
                    }});
                    if (vehicleId !== 'all' && bounds) {{
                        leafletMap.fitBounds([[bounds.minY, bounds.minX], [bounds.maxY, bounds.maxX]], {{ padding: [40, 40] }});
                    }} else if (vehicleId === 'all' && mapData && mapData.warehouse) {{
                        const all = [mapData.warehouse, ...(mapData.orders || []).map(o => o.location)];
                        if (all.length > 1) leafletMap.fitBounds(all, {{ padding: [40, 40] }});
                    }}
                }}
            }} catch (e) {{ console.warn('Leaflet update:', e); }}
            
            try {{
                if (leafletMap && leafletOrderLayers && leafletOrderLayers.length) {{
                    leafletOrderLayers.forEach(item => {{
                        const match = vehicleId === 'all' || item.vehicleId === vehicleId;
                        if (match) {{
                            if (!leafletMap.hasLayer(item.layer)) item.layer.addTo(leafletMap);
                            item.layer.setRadius(vehicleId === 'all' ? 6 : 9);
                            item.layer.setStyle({{ fillOpacity: vehicleId === 'all' ? 0.8 : 0.9 }});
                        }} else {{
                            if (leafletMap.hasLayer(item.layer)) item.layer.remove();
                        }}
                    }});
                }}
                if (leafletSequenceLayer) leafletSequenceLayer.clearLayers();
                if (vehicleId !== 'all' && leafletMap && leafletOrderLayers && leafletOrderLayers.length) {{
                    const orders = leafletOrderLayers.filter(o => o.vehicleId === vehicleId).sort((a,b) => (a.seq||0) - (b.seq||0));
                    orders.forEach(o => {{
                        const pos = o.layer.getLatLng();
                        const seq = o.seq != null ? o.seq : '';
                        if (seq === '') return;
                        const m = L.marker(pos, {{ icon: L.divIcon({{ html: '<div style="background:#fff;border:1px solid #333;border-radius:50%;width:18px;height:18px;line-height:16px;text-align:center;font-size:10px;font-weight:bold;color:#000">' + seq + '</div>', className: 'seq-label', iconSize: [18, 18], iconAnchor: [9, 9] }}), zIndexOffset: 500 }});
                        m.bindTooltip('Order ' + o.orderId, {{ permanent: false, direction: 'top', className: 'order-tooltip' }});
                        leafletSequenceLayer.addLayer(m);
                    }});
                }}
            }} catch (e) {{ console.warn('Leaflet orders/seq:', e); }}
            
            try {{
                const routeList = mapData.routes || [];
                const filtered = (vehicleId === 'all' || !routeList.length) ? routeList : routeList.filter(r => r.vehicle_id === vehicleId);
                if (filtered.length > 0 && chartInstances.distance && chartInstances.distance.data) {{
                    chartInstances.distance.data.labels = filtered.map(r => 'Vehicle ' + r.vehicle_id);
                    chartInstances.distance.data.datasets[0].data = filtered.map(r => parseFloat(r.distance || 0));
                    chartInstances.distance.update('none');
                }}
                if (filtered.length > 0 && chartInstances.time && chartInstances.time.data) {{
                    chartInstances.time.data.labels = filtered.map(r => 'Vehicle ' + r.vehicle_id);
                    chartInstances.time.data.datasets[0].data = filtered.map(r => parseFloat(r.time || 0));
                    chartInstances.time.update('none');
                }}
                if (filtered.length > 0 && chartInstances.utilization && chartInstances.utilization.data) {{
                    chartInstances.utilization.data.labels = filtered.map(r => 'Vehicle ' + r.vehicle_id);
                    chartInstances.utilization.data.datasets[0].data = filtered.map(r => parseFloat(r.capacity_used_pct || 0));
                    chartInstances.utilization.update('none');
                }}
                if (filtered.length > 0 && chartInstances.load && chartInstances.load.data) {{
                    chartInstances.load.data.datasets = filtered.map((r, idx) => ({{
                        label: 'Vehicle ' + r.vehicle_id,
                        data: (r.stops || []).map(s => s.load),
                        borderColor: vehicleColors[(vehicleId === 'all' ? idx : (vehicleId - 1)) % vehicleColors.length],
                        backgroundColor: (vehicleColors[(vehicleId === 'all' ? idx : (vehicleId - 1)) % vehicleColors.length] || '#666').replace(')', ', 0.1)').replace('rgb', 'rgba'),
                        tension: 0.4,
                        fill: false
                    }}));
                    chartInstances.load.data.labels = (filtered[0] && filtered[0].stops) ? filtered[0].stops.map(s => s.location) : [];
                    chartInstances.load.update('none');
                }}
            }} catch (e) {{ console.warn('Chart update:', e); }}
            
            // Update route cards
            document.querySelectorAll('.route-card').forEach(card => {{
                card.classList.remove('active');
                if (vehicleId === 'all' || card.getAttribute('data-vehicle-id') === vehicleId.toString()) {{
                    card.classList.add('active');
                }}
            }});
            
        }}
        
        // Initialize charts
        function initCharts() {{
            if (typeof Chart === 'undefined') {{
                console.error('Chart.js not loaded');
                return;
            }}
            
            const routes = mapData.routes;
            if (!routes || routes.length === 0) {{
                console.error('No route data available');
                return;
            }}
            
            const vehicleLabels = routes.map(r => 'Vehicle ' + r.vehicle_id);
            const distances = routes.map(r => parseFloat(r.distance || 0));
            const times = routes.map(r => parseFloat(r.time || 0));
            const utilizations = routes.map(r => parseFloat(r.capacity_used_pct || 0));
            
            const distanceCtx = document.getElementById('distanceChart');
            const timeCtx = document.getElementById('timeChart');
            const utilCtx = document.getElementById('utilizationChart');
            
            if (!distanceCtx || !timeCtx || !utilCtx) {{
                console.error('Chart canvas elements not found');
                return;
            }}
            
            // Distance Chart (store instance for vehicle-filter updates)
            chartInstances.distance = new Chart(distanceCtx, {{
                type: 'bar',
                data: {{
                    labels: vehicleLabels,
                    datasets: [{{
                        label: 'Distance (km)',
                        data: distances,
                        backgroundColor: vehicleColors.slice(0, routes.length),
                        borderColor: vehicleColors.slice(0, routes.length).map(c => c.replace('0.8', '1')),
                        borderWidth: 2
                    }}]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        title: {{ display: true, text: 'Distance per Vehicle', font: {{ size: 16 }} }},
                        legend: {{ display: false }}
                    }},
                    scales: {{
                        y: {{ beginAtZero: true, title: {{ display: true, text: 'Distance (km)' }} }}
                    }}
                }}
            }});
            
            // Time Chart
            chartInstances.time = new Chart(timeCtx, {{
                type: 'bar',
                data: {{
                    labels: vehicleLabels,
                    datasets: [{{
                        label: 'Time (hours)',
                        data: times,
                        backgroundColor: vehicleColors.slice(0, routes.length),
                        borderColor: vehicleColors.slice(0, routes.length).map(c => c.replace('0.8', '1')),
                        borderWidth: 2
                    }}]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        title: {{ display: true, text: 'Time per Vehicle', font: {{ size: 16 }} }},
                        legend: {{ display: false }}
                    }},
                    scales: {{
                        y: {{ beginAtZero: true, title: {{ display: true, text: 'Time (hours)' }} }}
                    }}
                }}
            }});
            
            // Utilization Chart
            chartInstances.utilization = new Chart(utilCtx, {{
                type: 'bar',
                data: {{
                    labels: vehicleLabels,
                    datasets: [{{
                        label: 'Utilization (%)',
                        data: utilizations,
                        backgroundColor: vehicleColors.slice(0, routes.length),
                        borderColor: vehicleColors.slice(0, routes.length).map(c => c.replace('0.8', '1')),
                        borderWidth: 2
                    }}]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        title: {{ display: true, text: 'Capacity Utilization', font: {{ size: 16 }} }},
                        legend: {{ display: false }}
                    }},
                    scales: {{
                        y: {{ beginAtZero: true, max: 100, title: {{ display: true, text: 'Utilization (%)' }} }}
                    }}
                }}
            }});
        }}
        
        // Initialize timeline (axis starts at 8:00, ends at 18:00 or data max)
        function initTimeline() {{
            const wrapper = document.getElementById('timelineWrapper');
            if (!wrapper) {{
                console.error('Timeline wrapper not found');
                return;
            }}
            wrapper.innerHTML = '';
            const axisDiv = document.createElement('div');
            axisDiv.className = 'timeline-axis';
            wrapper.appendChild(axisDiv);
            
            const routes = mapData.routes;
            if (!routes || routes.length === 0) {{
                console.error('No route data for timeline');
                return;
            }}
            
            // Timeline starts at 8:00, ends at 18:00 or latest event
            const minTime = 8;
            let maxTime = 18;
            routes.forEach(route => {{
                route.stops.forEach(stop => {{
                    const t = parseTime(stop.arrival);
                    if (t > maxTime) maxTime = t;
                    const tDep = parseTime(stop.departure);
                    if (tDep > maxTime) maxTime = tDep;
                }});
            }});
            
            const timeRange = maxTime - minTime || 1;
            const width = 1000;
            const scale = width / timeRange;
            const vehicleHeight = 45;
            const startTop = 70;
            
            routes.forEach((route, routeIdx) => {{
                const vehicleDiv = document.createElement('div');
                vehicleDiv.className = 'timeline-vehicle';
                vehicleDiv.style.top = (routeIdx * vehicleHeight + startTop) + 'px';
                
                const label = document.createElement('div');
                label.className = 'timeline-label';
                label.textContent = 'Vehicle ' + route.vehicle_id;
                vehicleDiv.appendChild(label);
                
                route.stops.forEach((stop, stopIdx) => {{
                    const time = parseTime(stop.arrival);
                    if (time >= minTime && time <= maxTime && (stop.location === 'Warehouse' ? (stopIdx === 0 || stopIdx === route.stops.length - 1) : true)) {{
                        const x = (time - minTime) * scale;
                        const stopMarker = document.createElement('div');
                        stopMarker.className = 'timeline-stop';
                        stopMarker.style.left = (120 + x) + 'px';
                        stopMarker.title = stop.location + ' at ' + (stop.arrival || stop.arrival_readable);
                        vehicleDiv.appendChild(stopMarker);
                    }}
                    if (stopIdx < route.stops.length - 1) {{
                        const nextStop = route.stops[stopIdx + 1];
                        const startTime = parseTime(stop.departure);
                        const nextTime = parseTime(nextStop.arrival);
                        const x = (startTime - minTime) * scale;
                        const segW = Math.max((nextTime - startTime) * scale, 3);
                        const bar = document.createElement('div');
                        bar.className = 'timeline-bar';
                        bar.style.left = (120 + Math.max(0, x)) + 'px';
                        bar.style.width = segW + 'px';
                        bar.style.backgroundColor = vehicleColors[routeIdx % vehicleColors.length];
                        const durationMin = ((nextTime - startTime) * 60).toFixed(1);
                        bar.title = stop.location + ' → ' + nextStop.location + '\\n' + (stop.departure || '') + ' - ' + (nextStop.arrival || '') + ' (' + durationMin + ' min)';
                        vehicleDiv.appendChild(bar);
                        if (nextStop.location && nextStop.location.indexOf('Break') !== -1) {{
                            const breakEnd = parseTime(nextStop.departure);
                            const breakW = Math.max((breakEnd - nextTime) * scale, 3);
                            const breakBar = document.createElement('div');
                            breakBar.className = 'timeline-bar timeline-break';
                            breakBar.style.left = (120 + (nextTime - minTime) * scale) + 'px';
                            breakBar.style.width = breakW + 'px';
                            breakBar.style.backgroundColor = '#1976d2';
                            breakBar.style.opacity = '0.9';
                            breakBar.title = nextStop.location + '\\n' + (nextStop.arrival || '') + ' - ' + (nextStop.departure || '');
                            vehicleDiv.appendChild(breakBar);
                        }}
                    }}
                }});
                
                wrapper.appendChild(vehicleDiv);
            }});
            
            // Add time labels from 8:00 (every hour or every 30 min if range is small)
            const labelInterval = timeRange > 8 ? 1 : 0.5;
            const startLabel = minTime;
            const endLabel = Math.floor(maxTime / labelInterval) * labelInterval;
            
            for (let time = startLabel; time <= endLabel; time += labelInterval) {{
                const x = (time - minTime) * scale;
                const label = document.createElement('div');
                label.style.position = 'absolute';
                label.style.left = (120 + x) + 'px';
                label.style.top = '35px';
                label.style.fontSize = '11px';
                label.style.fontWeight = '600';
                label.style.color = '#333';
                label.style.transform = 'translateX(-50%)';
                label.textContent = formatTimeLabel(time);
                wrapper.appendChild(label);
                
                // Add tick mark
                const tick = document.createElement('div');
                tick.style.position = 'absolute';
                tick.style.left = (120 + x) + 'px';
                tick.style.top = '48px';
                tick.style.width = '2px';
                tick.style.height = '5px';
                tick.style.background = '#333';
                tick.style.transform = 'translateX(-50%)';
                wrapper.appendChild(tick);
            }}
        }}
        
        // Initialize load chart
        function initLoadChart() {{
            if (typeof Chart === 'undefined') {{
                console.error('Chart.js not loaded for load chart');
                return;
            }}
            
            const loadCtx = document.getElementById('loadChart');
            if (!loadCtx) {{
                console.error('Load chart canvas not found');
                return;
            }}
            
            const routes = mapData.routes;
            if (!routes || routes.length === 0) {{
                console.error('No route data for load chart');
                return;
            }}
            
            const datasets = [];
            
            routes.forEach((route, idx) => {{
                const stops = route.stops;
                const loads = stops.map(s => s.load);
                
                datasets.push({{
                    label: 'Vehicle ' + route.vehicle_id,
                    data: loads,
                    borderColor: vehicleColors[idx % vehicleColors.length],
                    backgroundColor: vehicleColors[idx % vehicleColors.length].replace(')', ', 0.1)').replace('rgb', 'rgba'),
                    tension: 0.4,
                    fill: false
                }});
            }});
            
            const allLabels = routes[0] ? routes[0].stops.map(s => s.location) : [];
            
            chartInstances.load = new Chart(loadCtx, {{
                type: 'line',
                data: {{
                    labels: allLabels,
                    datasets: datasets
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        title: {{ display: true, text: 'Load Over Time by Vehicle', font: {{ size: 16 }} }},
                        legend: {{ display: true }}
                    }},
                    scales: {{
                        y: {{ beginAtZero: true, title: {{ display: true, text: 'Remaining Load (units)' }} }},
                        x: {{ title: {{ display: true, text: 'Stop' }} }}
                    }}
                }}
            }});
        }}
        
        // Helper functions
        function parseTime(timeStr) {{
            if (typeof timeStr === 'number' && !isNaN(timeStr)) return timeStr;
            if (!timeStr) return 0;
            const parts = String(timeStr).split(':');
            if (parts.length >= 2) {{
                const hours = parseInt(parts[0], 10) || 0;
                const minutes = parseInt(parts[1], 10) || 0;
                return hours + minutes / 60;
            }}
            const n = parseFloat(timeStr);
            return isNaN(n) ? 0 : n;
        }}
        
        function formatTimeLabel(decimalHours) {{
            const hours = Math.floor(decimalHours);
            const minutes = Math.floor((decimalHours - hours) * 60);
            return hours + ':' + minutes.toString().padStart(2, '0');
        }}
        
        // Route filtering and search — sync map and charts when vehicle filter changes
        function filterRoutes() {{
            const searchTerm = document.getElementById('routeSearch').value.toLowerCase();
            const vehicleFilterEl = document.getElementById('vehicleFilter');
            const vehicleFilter = vehicleFilterEl ? vehicleFilterEl.value : 'all';
            const routeCards = document.querySelectorAll('.route-card');
            
            routeCards.forEach(card => {{
                const vehicleId = card.getAttribute('data-vehicle-id');
                const text = card.textContent.toLowerCase();
                const matchesSearch = !searchTerm || text.includes(searchTerm);
                const matchesFilter = vehicleFilter === 'all' || vehicleId === vehicleFilter;
                card.style.display = (matchesSearch && matchesFilter) ? 'block' : 'none';
            }});
            // Sync map and charts with vehicle filter
            const v = (vehicleFilter === 'all' || vehicleFilter === '') ? 'all' : (parseInt(vehicleFilter, 10) || 'all');
            highlightRoute(v);
            document.querySelectorAll('.route-btn').forEach(btn => {{
                btn.classList.remove('active');
                if (btn.textContent === 'All Routes' && vehicleFilter === 'all') btn.classList.add('active');
                if (btn.textContent === 'Vehicle ' + vehicleFilter) btn.classList.add('active');
            }});
        }}
        
        // Create route cards in details panel
        function createRouteCards() {{
            const routeList = document.getElementById('routeList');
            if (!routeList) return;
            
            routeList.innerHTML = '';
            
            mapData.routes.forEach(route => {{
                const card = document.createElement('div');
                card.className = 'route-card';
                card.setAttribute('data-vehicle-id', route.vehicle_id);
                card.onclick = () => {{
                    highlightRoute(route.vehicle_id);
                    // Expand this card
                    document.querySelectorAll('.route-card').forEach(c => c.classList.remove('expanded', 'active'));
                    card.classList.add('expanded', 'active');
                }};
                
                const header = document.createElement('div');
                header.className = 'route-card-header';
                
                const title = document.createElement('div');
                title.className = 'route-card-title';
                title.textContent = `Vehicle ${{route.vehicle_id}}`;
                
                const metrics = document.createElement('div');
                metrics.className = 'route-card-metrics';
                metrics.innerHTML = `
                    <div class="route-card-metric">📏 ${{route.distance.toFixed(1)}} km</div>
                    <div class="route-card-metric">⏱️ ${{route.time.toFixed(1)}} hrs</div>
                    <div class="route-card-metric">📦 ${{route.capacity_used_pct.toFixed(0)}}%</div>
                `;
                
                header.appendChild(title);
                header.appendChild(metrics);
                
                const details = document.createElement('div');
                details.className = 'route-card-details';
                const stopsList = route.stops.filter(s => s.location !== 'Warehouse' && !(s.location && s.location.indexOf('Break') !== -1)).map(s => s.location).join(' → ');
                let breaksHtml = '';
                if (route.breaks && route.breaks.length > 0) {{
                    const fmt = (h) => {{ const hr = Math.floor(h); const mn = Math.floor((h - hr) * 60); return hr + ':' + String(mn).padStart(2, '0'); }};
                    const breakStr = route.breaks.map(b => fmt(b.start) + '–' + fmt(b.end) + ' (' + (b.duration_minutes || 0) + ' min)').join('; ');
                    breaksHtml = `<div style="margin-top: 8px; padding: 8px; background: #e8f5e9; border-radius: 6px; font-size: 0.9em;"><strong>☕ Breaks:</strong> ${{breakStr}}</div>`;
                }}
                details.innerHTML = `
                    <div style="margin-top: 10px;">
                        <strong>Stops:</strong> ${{route.stops.length}}
                    </div>
                    <div style="margin-top: 5px; font-size: 0.9em; color: #666;">
                        ${{stopsList}}
                    </div>
                    ${{breaksHtml}}
                `;
                
                card.appendChild(header);
                card.appendChild(details);
                routeList.appendChild(card);
            }});
        }}
        
        // Export functions
        function exportToPDF() {{
            window.print();
        }}
        
        function exportToJSON() {{
            const data = {{
                mapData: mapData,
                solution: mapData.routes,
                exportedAt: new Date().toISOString()
            }};
            const blob = new Blob([JSON.stringify(data, null, 2)], {{ type: 'application/json' }});
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'vrp_solution_' + new Date().toISOString().split('T')[0] + '.json';
            a.click();
            URL.revokeObjectURL(url);
        }}
        
    </script>
</body>
</html>
"""
    
    with open(filename, 'w') as f:
        f.write(html_content)
    
    return filename


def generate_route_map(data, solution_data, filename="output/route_map.png"):
    """
    Generate a visual map showing routes for each vehicle.
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
        filename: Output image filename
    """
    if not MATPLOTLIB_AVAILABLE:
        return None
    
    fig, ax = plt.subplots(figsize=(14, 10))
    
    # Colors for different vehicles
    colors = ['#FF6B6B', '#4ECDC4', '#45B7D1', '#FFA07A', '#98D8C8', '#F7DC6F', '#BB8FCE', '#85C1E2']
    
    # Plot warehouse
    # location = (latitude, longitude); plot x=longitude, y=latitude
    warehouse = data['warehouse']['location']
    wh_x, wh_y = warehouse[1], warehouse[0]  # lon, lat
    ax.scatter(wh_x, wh_y, c='red', s=300, marker='s', 
               edgecolors='black', linewidths=2, label='Warehouse', zorder=5)
    ax.annotate('Warehouse', (wh_x, wh_y), xytext=(5, 5), textcoords='offset points', fontsize=10, fontweight='bold')
    
    for order in data['orders']:
        x, y = order['location'][1], order['location'][0]  # lon, lat
        ax.scatter(x, y, c='gray', s=100, marker='o', alpha=0.6, zorder=3)
        ax.annotate(f"O{order['id']}", (x, y), xytext=(5, 5), textcoords='offset points', fontsize=8)
    
    for idx, route in enumerate(solution_data["routes"]):
        color = colors[idx % len(colors)]
        vehicle_id = route['vehicle_id']
        x_coords, y_coords = [], []
        for stop in route['stops']:
            if stop['location'] == "Warehouse":
                x_coords.append(wh_x); y_coords.append(wh_y)
            else:
                order_id = int(stop['location'].split()[-1])
                order = data['orders'][order_id - 1]
                x_coords.append(order['location'][1]); y_coords.append(order['location'][0])
        ax.plot(x_coords, y_coords, color=color, linewidth=2.5, alpha=0.7, label=f'Vehicle {vehicle_id}', zorder=2)
        for i in range(len(x_coords) - 1):
            ax.annotate('', xy=(x_coords[i+1], y_coords[i+1]), xytext=(x_coords[i], y_coords[i]),
                       arrowprops=dict(arrowstyle='->', color=color, lw=1.5, alpha=0.6))
    
    ax.set_xlabel('Longitude', fontsize=12, fontweight='bold')
    ax.set_ylabel('Latitude', fontsize=12, fontweight='bold')
    ax.set_title('Vehicle Routing Problem - Route Visualization', 
                fontsize=16, fontweight='bold', pad=20)
    ax.grid(True, alpha=0.3, linestyle='--')
    ax.legend(loc='upper right', fontsize=10, framealpha=0.9)
    ax.set_aspect('equal', adjustable='box')
    
    plt.tight_layout()
    plt.savefig(filename, dpi=150, bbox_inches='tight')
    plt.close()
    
    return filename


def print_solution_table(data, solution_data, compliance):
    """
    Print solution using formatted tables (if tabulate is available).
    
    Args:
        data: Problem data dictionary
        solution_data: Solution data dictionary
        compliance: Constraint compliance dictionary
    """
    if not TABULATE_AVAILABLE:
        return
    
    print("\n" + "=" * 80)
    print("📊 SOLUTION SUMMARY TABLE")
    print("=" * 80)
    
    # Summary table
    break_status = "✓ Satisfied" if compliance.get("breaks", True) else "✗ Violated"
    if not compliance.get("breaks_required"):
        break_status = "N/A (no breaks required)"
    summary_data = [
        ["Total Distance", f"{solution_data['total_distance']:.1f} km"],
        ["Total Time", f"{solution_data['total_time']:.1f} hours"],
        ["Orders Served", f"{solution_data['orders_served']}/{solution_data['total_orders']}"],
        ["Average Utilization", f"{solution_data['average_utilization']:.1f}%"],
        ["Break Constraint", break_status],
        ["All Constraints Satisfied", "✓ Yes" if compliance['all_satisfied'] else "✗ No"]
    ]
    print("\n" + tabulate(summary_data, headers=["Metric", "Value"], tablefmt="grid"))
    
    # Route tables
    for route in solution_data["routes"]:
        print(f"\n{'=' * 80}")
        print(f"🚚 VEHICLE {route['vehicle_id']} - Route Details")
        print("=" * 80)
        
        # Route summary
        route_summary = [
            ["Route", " → ".join(route['route'])],
            ["Distance", f"{route['distance']:.1f} km"],
            ["Time", f"{route['time']:.1f} hours"],
            ["Capacity Used", f"{route['load']}/{route['capacity']} ({route['capacity_used_pct']:.1f}%)"],
            ["Return Time", route['return_time_readable']]
        ]
        print("\n" + tabulate(route_summary, headers=["Metric", "Value"], tablefmt="grid"))
        
        # Stops table
        stops_data = []
        for stop in route['stops']:
            if stop['location'] == "Warehouse":
                location_str = f"({data['warehouse']['location'][0]}, {data['warehouse']['location'][1]})"
                tw_str = "-"
            else:
                order_id = int(stop['location'].split()[-1])
                order = data['orders'][order_id - 1]
                location_str = f"({order['location'][0]:.2f}, {order['location'][1]:.2f})"
                tw_start = format_time(order["time_window"][0])
                tw_end = format_time(order["time_window"][1])
                tw_str = f"{tw_start} - {tw_end}"
            
            stops_data.append([
                stop['location'],
                location_str,
                stop['arrival_readable'],
                stop['departure_readable'],
                f"{stop['load']} units",
                tw_str
            ])
        
        print("\n" + tabulate(stops_data, 
                             headers=["Stop", "Location", "Arrival", "Departure", "Remaining Load", "Time Window"],
                             tablefmt="grid"))
    
    print("\n" + "=" * 80 + "\n")
