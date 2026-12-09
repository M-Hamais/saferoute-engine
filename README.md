# SafeRoute

SafeRoute is a small incident-aware routing API and browser map for a sample Lahore road network. It recalculates shortest routes from current SQLite incidents on every request. It is a hackathon demo, not an operational emergency navigation service.

## Architecture

```mermaid
flowchart LR
    Browser[Leaflet map] --> API[FastAPI routers]
    API --> Routing[Incident penalties and alternatives]
    Routing --> Graph[In-memory road graph / Dijkstra]
    Routing --> DB[(SQLite incident database)]
    Graph --> JSON[data/roads.json]
```

## Setup and run

Requires Python 3.11+.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is at `http://127.0.0.1:8000`, Swagger UI at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs), and the map at [http://127.0.0.1:8000/map](http://127.0.0.1:8000/map). The first startup creates `saferoute.db` and seeds two active sample incidents. Set `SAFEROUTE_SEED_DEMO=false` to disable demo seeding.

Run tests:

```powershell
pytest -q
```

## API examples

Use the base URL `http://127.0.0.1:8000`.

```powershell
# Health
curl.exe http://127.0.0.1:8000/health

# Road network
curl.exe http://127.0.0.1:8000/roads

# Find nearest intersection (coordinates validated; network radius is 15 km)
curl.exe "http://127.0.0.1:8000/nodes/nearest?lat=31.5115&lng=74.344"

# Search intersection names (case-insensitive partial match; empty q returns [])
curl.exe "http://127.0.0.1:8000/nodes/search?q=liberty"
curl.exe "http://127.0.0.1:8000/nodes/search"

# Map page (open in a browser to use the map)
curl.exe http://127.0.0.1:8000/map

# Create incident
curl.exe -X POST http://127.0.0.1:8000/incidents -H "Content-Type: application/json" -d "{\"road_id\":\"liberty-kalma\",\"type\":\"closure\",\"severity\":5,\"description\":\"Emergency road closure\"}"

# List all incidents, or filter by active, resolved, or expired
curl.exe "http://127.0.0.1:8000/incidents"
curl.exe "http://127.0.0.1:8000/incidents?status=active"

# Get incident (replace 1 with its id)
curl.exe http://127.0.0.1:8000/incidents/1

# Update incident
curl.exe -X PATCH http://127.0.0.1:8000/incidents/1 -H "Content-Type: application/json" -d "{\"severity\":3,\"status\":\"active\"}"

# Resolve incident (soft delete)
curl.exe -X DELETE http://127.0.0.1:8000/incidents/1

# Calculate a route with the legacy defaults
curl.exe -X POST http://127.0.0.1:8000/route -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"alternatives\":2}"

# Choose a vehicle and allow or exclude streets
curl.exe -X POST http://127.0.0.1:8000/route -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"vehicle\":\"fire_truck\",\"allow_streets\":false}"

# List nearby reachable intersections ranked by travel time
curl.exe "http://127.0.0.1:8000/places/nearest?origin=liberty&vehicle=motorcycle&allow_streets=true"

# Check whether a destination fits a time budget (vehicle and street options are optional)
curl.exe -X POST http://127.0.0.1:8000/route/time-budget -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"minutes_available\":15,\"vehicle\":\"ambulance\",\"allow_streets\":true,\"alternatives\":3}"

# List intersections reachable within a time budget
curl.exe "http://127.0.0.1:8000/reachable?origin=liberty&minutes=10&vehicle=ambulance&allow_streets=true"
```

### Full demo flow

Run each command in PowerShell, replacing `INCIDENT_ID` with the id returned when reporting the closure:

```powershell
# 1. Baseline/current route
curl.exe -X POST http://127.0.0.1:8000/route -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"alternatives\":2}"

# 2. Close the direct first road segment
curl.exe -X POST http://127.0.0.1:8000/incidents -H "Content-Type: application/json" -d "{\"road_id\":\"liberty-kalma\",\"type\":\"closure\",\"severity\":5,\"description\":\"Demo closure\"}"

# 3. Route recalculates around the closure
curl.exe -X POST http://127.0.0.1:8000/route -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"alternatives\":2}"

# 4. Resolve the incident
curl.exe -X DELETE http://127.0.0.1:8000/incidents/INCIDENT_ID

# 5. Original route is available again
curl.exe -X POST http://127.0.0.1:8000/route -H "Content-Type: application/json" -d "{\"origin\":\"liberty\",\"destination\":\"gpo\",\"alternatives\":2}"
```

## Routing design

Road lengths are calculated at load time from node coordinates using the haversine formula. Dijkstra's algorithm with Python's `heapq` finds a minimum-travel-time path. Route request fields `vehicle` and `allow_streets` are optional; old request bodies use the ambulance profile and allow streets.

Active, unexpired accidents and obstructions multiply travel time; a closure blocks its road. When several incidents affect one road, the highest applicable penalty is used. Motorcycle routes ignore obstruction penalties but still obey closures.

Each route includes `straight_line_km` (haversine distance between its endpoints) and `detour_factor` (route distance divided by that straight-line distance). The map warns when the factor is above 1.6. These are geometry diagnostics only and do not influence route selection or costs.

The map's **Follow real streets (beta)** option requests a single OSRM geometry for each displayed route, erases small loops, and falls back to straight lines on failure, timeout, or an excessive detour. This is visual-only: SafeRoute continues to determine route choices and costs.

Run `python scripts/check_graph.py` to print unusually long links, low-degree intersections, and detour factors for ten reproducible sample pairs. The report is diagnostic only; it does not modify `data/roads.json`.

## Road classes and street travelability

Each sample road has a `road_class` (`highway`, `main`, or `street`), a `width_class` (`narrow`, `medium`, or `wide`), and optionally a speed limit. If a speed limit is not set, the configured class speed is used.

Estimated edge time is:

```text
(distance_km / effective_speed_kmh) * 3600 + junction_delay_seconds
effective_speed_kmh = (speed_limit_kmh or class_default_speed) * vehicle_speed_multiplier
incident penalties multiply the resulting time
```

Default speeds and junction delays:

| Road class | Default speed | Junction delay |
|---|---:|---:|
| Highway | 50 km/h | 5 seconds |
| Main | 35 km/h | 10 seconds |
| Street | 20 km/h | 15 seconds |

Vehicle profiles (width order is narrow < medium < wide):

| Vehicle | Minimum width | Speed multiplier | Obstruction penalty |
|---|---|---:|---|
| Ambulance | Narrow | 1.3 | Applies |
| Fire truck | Medium | 1.1 | Applies |
| Car | Narrow | 1.0 | Applies |
| Motorcycle | Narrow | 1.1 | Ignored; closures still block |

`allow_streets=false` excludes every street-class road. `/places/nearest` ranks reachable sample intersections by the same estimated travel time and accepts the same vehicle and street options. The demo has no separate POI catalogue, so its nearby-place cards are intersections from the road graph. Road classes, widths, speed limits, and speeds are approximate; assumed speeds do not account for live traffic, weather, or road conditions. `data/roads.json` includes a note about this sample data.

## Time budget and reachable area

`POST /route/time-budget` compares the fastest route and up to three alternatives with `minutes_available`. It returns feasibility, spare or late minutes, vehicle comparisons, and suggestions when time is tight or the trip is not feasible. `GET /reachable` runs a single-source Dijkstra from the origin and returns every intersection reachable within the requested minutes; the farthest node is the reachable node with the largest estimated travel time.

Routes that fit are ranked using a simple reliability score from 0 to 100. It starts at 100 and subtracts up to 35 points for low time slack, 12 points for each active incident on the route, up to 15 points based on the share of street distance, and 2 points for each intermediate junction. These weights are in `app/config.py`; scores are demo heuristics, not probabilities or safety guarantees.

All time values are estimates derived from assumed road speeds, vehicle multipliers, junction delays, and current incident reports. There is no live traffic or verified closure feed, so results can change significantly from real conditions.

## Postman

Import `http://127.0.0.1:8000/openapi.json` into Postman using **Import → Link** (or save the JSON from `/openapi.json` and import the file). Postman will create a collection from the documented endpoints and schemas.

## Assumptions and limitations

- The 22 intersections (including UET Lahore, Punjab University / Quaid-e-Azam Campus, and FC College) and road links are approximate demonstration data, not authoritative mapping data.
- The road graph is loaded into memory at process startup; restart the service after editing `data/roads.json`.
- SQLite stores incident reports locally in `saferoute.db`; this demo does not include authentication or concurrent production deployment hardening.
- The map uses Leaflet and OpenStreetMap tiles via public CDNs/services and requires internet access to display them.
- The browser sends location coordinates to SafeRoute for nearest-intersection lookup, intersection-search text to SafeRoute's local node search, and place-search text to Nominatim. No other personal data is sent.
- This project is not for real emergency use. Always follow official emergency-service instructions.
