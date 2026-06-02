import os
import random
import json
from datetime import datetime
import math

# -----------------------------
# CONFIG
# -----------------------------
NUM_ORDERS = 1000
NUM_VEHICLES = 50

# -----------------------------
# REAL BENGALURU LOCATIONS
# -----------------------------

# Real Logistics Hub: Peenya Industrial Area
WAREHOUSE_LOC = {
    "id": 0,
    "name": "Peenya Central Logistics Hub",
    "latitude": 13.0285,
    "longitude": 77.5197
}

# Major Residential/Commercial Hubs (Centers of demand)
# We will generate orders clustered around these points
NEIGHBORHOODS = [
    {"name": "Koramangala", "lat": 12.9352, "lon": 77.6245},
    {"name": "Indiranagar", "lat": 12.9716, "lon": 77.6412},
    {"name": "Whitefield", "lat": 12.9698, "lon": 77.7500},
    {"name": "Jayanagar", "lat": 12.9308, "lon": 77.5838},
    {"name": "HSR Layout", "lat": 12.9121, "lon": 77.6446},
    {"name": "Malleshwaram", "lat": 13.0031, "lon": 77.5643},
    {"name": "Electronic City", "lat": 12.8452, "lon": 77.6602},
    {"name": "Marathahalli", "lat": 12.9591, "lon": 77.6974},
    {"name": "Hebbal", "lat": 13.0354, "lon": 77.5988},
    {"name": "Banashankari", "lat": 12.9255, "lon": 77.5468}
]

# -----------------------------
# HELPERS
# -----------------------------
# Match data_loader validation bounds (and stay inside OSRM Bengaluru extract)
LAT_MIN, LAT_MAX = 12.8, 13.2
LON_MIN, LON_MAX = 77.4, 77.8


def get_clustered_location():
    """
    Pick a random neighborhood and generate a point nearby using 
    Gaussian distribution to simulate density.
    sigma=0.015 is roughly ~1–2 km spread.
    Clamped to Bengaluru bounds so validation and OSRM both succeed.
    """
    center = random.choice(NEIGHBORHOODS)
    
    # Generate random offsets (approx 1–2 km radius around the center)
    lat_offset = random.gauss(0, 0.015)
    lon_offset = random.gauss(0, 0.015)
    
    lat = round(min(LAT_MAX, max(LAT_MIN, center["lat"] + lat_offset)), 6)
    lon = round(min(LON_MAX, max(LON_MIN, center["lon"] + lon_offset)), 6)
    return {
        "lat": lat,
        "lon": lon,
        "area": center["name"]
    }

def random_time_window():
    # Business hours 07:00 to 18:00; windows 2–4 hours wide for better compliance
    start_hour = random.randint(7, 15)
    duration = random.randint(2, 4)
    end_hour = min(start_hour + duration, 18)
    return [float(start_hour), float(end_hour)]

# -----------------------------
# GENERATE ORDERS
# -----------------------------
orders = []
for i in range(1, NUM_ORDERS + 1):
    loc = get_clustered_location()
    
    orders.append({
        "id": i,
        "location_area": loc["area"], # Helpful for analytics
        "latitude": loc["lat"],
        "longitude": loc["lon"],
        "demand": random.choices([1, 2, 3, 5, 10], weights=[40, 30, 15, 10, 5])[0], # Weighted demand
        "time_window": random_time_window(),
        "service_time": round(random.uniform(8 / 60, 10 / 60), 4)  # 8–10 mins per order
    })

# -----------------------------
# GENERATE VEHICLES (heterogeneous capacity 150–220, driver breaks)
# -----------------------------
vehicles = []
for i in range(1, NUM_VEHICLES + 1):
    vehicles.append({
        "id": i,
        "capacity": random.randint(150, 220),
        "start_location": WAREHOUSE_LOC,
        "end_location": WAREHOUSE_LOC,
        "working_hours": [8.0, 18.0],
        "break_after_hours": 4.5,
        "break_duration_minutes": 30,
    })

# -----------------------------
# COMPILE & SAVE
# -----------------------------
data = {
    "metadata": {
        "description": "Realistic Synthetic VRP Data for Bengaluru",
        "generated_at": datetime.utcnow().isoformat(),
        "total_orders": NUM_ORDERS,
        "total_vehicles": NUM_VEHICLES
    },
    "warehouse": WAREHOUSE_LOC,
    "vehicles": vehicles,
    "orders": orders
}

filename = "data/bengaluru_realistic_vrp.json"
os.makedirs("data", exist_ok=True)
with open(filename, "w") as f:
    json.dump(data, f, indent=2)

print(f"Generated {filename}")
print(f"   - Warehouse: {WAREHOUSE_LOC['name']}")
print(f"   - Distribution: Clustered around {len(NEIGHBORHOODS)} major neighborhoods")
print(f"   - Total Demand: {sum(o['demand'] for o in orders)}")
