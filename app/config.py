from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ROADS_FILE = PROJECT_ROOT / "data" / "roads.json"
MAP_FILE = PROJECT_ROOT / "static" / "index.html"
DATABASE_URL = f"sqlite:///{PROJECT_ROOT / 'saferoute.db'}"

INCIDENT_PENALTIES = {
    "closure": None,
    "accident": lambda severity: 2.0 + 0.5 * severity,
    "obstruction": lambda severity: 1.2 + 0.2 * severity,
}
