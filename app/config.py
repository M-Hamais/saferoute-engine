from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ROADS_FILE = PROJECT_ROOT / "data" / "roads.json"
MAP_FILE = PROJECT_ROOT / "static" / "index.html"
DATABASE_URL = f"sqlite:///{PROJECT_ROOT / 'saferoute.db'}"
MAX_NEAREST_NODE_DISTANCE_KM = 15.0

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
