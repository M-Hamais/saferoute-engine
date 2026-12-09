import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
ROADS_FILE = PROJECT_ROOT / "data" / "roads.json"
PLACES_FILE = PROJECT_ROOT / "data" / "places.json"
OSM_GRAPH_FILE = PROJECT_ROOT / "data" / "osm_graph.json.gz"
OSM_PLACES_FILE = PROJECT_ROOT / "data" / "osm_places.json"
MAP_FILE = PROJECT_ROOT / "static" / "index.html"
DATABASE_URL = f"sqlite:///{PROJECT_ROOT / 'saferoute.db'}"
MAX_NEAREST_NODE_DISTANCE_KM = 15.0
GRAPH_SOURCE = os.getenv("GRAPH_SOURCE", "osm").strip().lower()
OSM_BBOX = {
    "south": 31.48,
    "west": 74.27,
    "north": 31.60,
    "east": 74.40,
}
SPATIAL_CELL_SIZE_M = 200
MAX_SNAP_NODE_M = 300
MAX_SNAP_EDGE_M = 200
MAX_ROADS_RESPONSE = 3000
MAX_REACHABLE_POINTS = 1500

# These are intentionally configurable: motorway/trunk links are highway class,
# while primary/secondary links use the main-road speed profile.
OSM_ROAD_CLASSES = {
    "motorway": "highway",
    "motorway_link": "highway",
    "trunk": "highway",
    "trunk_link": "highway",
    "primary": "main",
    "primary_link": "main",
    "secondary": "main",
    "secondary_link": "main",
    "tertiary": "main",
    "tertiary_link": "main",
    "unclassified": "street",
    "residential": "street",
    "living_street": "street",
    "unclassified_link": "street",
    "residential_link": "street",
    "living_street_link": "street",
}

DEFAULT_SPEEDS_KMH = {
    "highway": 50,
    "main": 35,
    "street": 20,
}

JUNCTION_DELAY_SECONDS = {
    "highway": 5,
    "main": 10,
    "street": 15,
}

WIDTH_ORDER = {"narrow": 0, "medium": 1, "wide": 2}

# Minimum clear width and speed effect used by each demo vehicle profile.
VEHICLE_PROFILES = {
    "ambulance": {
        "minimum_width": "narrow",
        "speed_multiplier": 1.3,
        "ignore_obstruction_penalties": False,
    },
    "fire_truck": {
        "minimum_width": "medium",
        "speed_multiplier": 1.1,
        "ignore_obstruction_penalties": False,
    },
    "car": {
        "minimum_width": "narrow",
        "speed_multiplier": 1.0,
        "ignore_obstruction_penalties": False,
    },
    "motorcycle": {
        "minimum_width": "narrow",
        "speed_multiplier": 1.1,
        "ignore_obstruction_penalties": True,
    },
}

INCIDENT_PENALTIES = {
    "closure": None,
    "accident": lambda severity: 2.0 + 0.5 * severity,
    "obstruction": lambda severity: 1.2 + 0.2 * severity,
}

# Maximum reliability deductions: low slack, each incident, street share, and
# each intermediate junction respectively.
RELIABILITY_WEIGHTS = {
    "low_slack": 35.0,
    "incident": 12.0,
    "street_share": 15.0,
    "junction": 2.0,
}
