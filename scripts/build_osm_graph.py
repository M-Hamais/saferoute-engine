"""Download and cache a small OSM road graph for SafeRoute."""

import gzip
import io
import json
import math
import re
import sys
import time
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import (
    OSM_BBOX,
    OSM_GRAPH_FILE,
    OSM_PLACES_FILE,
    OSM_ROAD_CLASSES,
)

OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
TIMEOUT_SECONDS = 180
MAX_RETRIES = 3
MAX_CACHE_BYTES = 25 * 1024 * 1024
MAX_EDGE_METERS = 400
ALLOWED_HIGHWAYS = tuple(OSM_ROAD_CLASSES)
AMENITY_CATEGORIES = {
    "hospital": "hospital",
    "clinic": "hospital",
    "police": "police",
    "fire_station": "fire_station",
    "pharmacy": "pharmacy",
    "fuel": "fuel",
    "restaurant": "food",
    "fast_food": "food",
    "cafe": "food",
}
SHOP_VALUES = {"supermarket", "convenience", "bakery", "mall"}
UNNAMED_CATEGORIES = {"hospital", "police", "fire_station", "pharmacy", "fuel"}


def build_query(bbox: dict[str, float], kind: str) -> str:
    box = ",".join(
        str(bbox[key]) for key in ("south", "west", "north", "east")
    )
    if kind == "roads":
        highway_values = "|".join(ALLOWED_HIGHWAYS)
        return (
            '[out:json][timeout:180];'
            f'way["highway"~"^({highway_values})$"]({box});'
            "out geom;"
        )
    amenities = "|".join(AMENITY_CATEGORIES)
    shops = "|".join(sorted(SHOP_VALUES))
    return (
        '[out:json][timeout:180];('
        f'node["amenity"~"^({amenities})$"]({box});'
        f'way["amenity"~"^({amenities})$"]({box});'
        f'node["shop"~"^({shops})$"]({box});'
        f'way["shop"~"^({shops})$"]({box});'
        ");out center;"
    )


def fetch_overpass(query: str, post=requests.post) -> dict:
    """Try both public endpoints with bounded retries and a long query timeout."""
    last_error = None
    timed_out = False
    for attempt in range(MAX_RETRIES + 1):
        endpoint = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
        try:
            response = post(
                endpoint,
                data={"data": query},
                timeout=TIMEOUT_SECONDS,
                headers={"User-Agent": "SafeRoute-Hackathon/1.0"},
            )
            response.raise_for_status()
            payload = response.json()
            if "elements" not in payload:
                raise ValueError("Overpass response has no elements array")
            return payload
        except (requests.RequestException, ValueError) as error:
            last_error = error
            timed_out = timed_out or isinstance(error, requests.Timeout)
            print(
                f"Overpass attempt {attempt + 1}/{MAX_RETRIES + 1} failed "
                f"({endpoint}): {error}",
                file=sys.stderr,
            )
            if attempt < MAX_RETRIES:
                time.sleep(min(2 ** attempt, 8))

    if timed_out:
        print(
            "Overpass timed out after retries. Try a smaller bounding box, for "
            "example south=31.51, west=74.31, north=31.57, east=74.37.",
            file=sys.stderr,
        )
    raise RuntimeError(f"Unable to fetch OSM data: {last_error}")


def haversine_m(first: tuple[float, float], second: tuple[float, float]) -> float:
    radius_m = 6_371_000
    lat1, lat2 = math.radians(first[0]), math.radians(second[0])
    delta_lat = lat2 - lat1
    delta_lng = math.radians(second[1] - first[1])
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
    )
    return 2 * radius_m * math.asin(math.sqrt(value))


def road_width(highway: str, tags: dict) -> str:
    base = highway.removesuffix("_link")
    if base in {"motorway", "trunk", "primary", "secondary"}:
        width = "wide"
    elif base == "tertiary":
        width = "medium"
    else:
        width = "narrow"

    lane_values = [int(value) for value in re.findall(r"\d+", tags.get("lanes", ""))]
    if lane_values and max(lane_values) >= 2:
        if width == "narrow":
            width = "medium"
        elif width == "medium":
            width = "wide"
    return width


def numeric_speed(tags: dict) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", str(tags.get("maxspeed", "")))
    if not match:
        return None
    speed = float(match.group())
    if "mph" in str(tags.get("maxspeed", "")).lower():
        speed *= 1.60934
    return speed if speed > 0 else None


def parse_osm_roads(elements: list[dict]) -> dict:
    """Keep junctions and way ends, merging intermediate OSM points into edges."""
    ways = []
    way_references: dict[str, set[str]] = {}
    coordinates: dict[str, tuple[float, float]] = {}
    for way in elements:
        tags = way.get("tags", {})
        highway = tags.get("highway")
        node_ids = [str(node_id) for node_id in way.get("nodes", [])]
        geometry = way.get("geometry", [])
        if highway not in OSM_ROAD_CLASSES or len(node_ids) < 2:
            continue
        if len(node_ids) != len(geometry):
            continue
        points = []
        for node_id, point in zip(node_ids, geometry):
            coordinate = (float(point["lat"]), float(point["lon"]))
            coordinates[node_id] = coordinate
            points.append(coordinate)
            way_references.setdefault(node_id, set()).add(str(way["id"]))
        ways.append((way, node_ids, points, tags, highway))

    anchors: dict[str, set[int]] = {}
    node_road_names: dict[str, set[str]] = {}
    for way, node_ids, _, _, _ in ways:
        keep = {0, len(node_ids) - 1}
        keep.update(index for index, node_id in enumerate(node_ids)
                    if len(way_references[node_id]) >= 2)
        anchors[str(way["id"])] = keep
        way_name = way.get("tags", {}).get("name:en") or way.get("tags", {}).get("name")
        if way_name:
            for index in keep:
                node_road_names.setdefault(node_ids[index], set()).add(way_name)

    nodes: dict[str, dict] = {}
    edges = []
    for way, original_ids, original_points, tags, highway in ways:
        node_ids = list(original_ids)
        points = list(original_points)
        keep = anchors[str(way["id"])]
        anchor_flags = [index in keep for index in range(len(node_ids))]
        oneway_value = str(tags.get("oneway", "")).lower()
        if oneway_value == "-1":
            node_ids.reverse()
            points.reverse()
            anchor_flags.reverse()

        # Very sparse OSM ways occasionally have a single long gap. Insert a
        # virtual graph node along it so every cached edge remains short.
        expanded_ids = [node_ids[0]]
        expanded_points = [points[0]]
        expanded_anchors = [True]
        for index in range(1, len(points)):
            first, second = points[index - 1], points[index]
            gap_m = haversine_m(first, second)
            pieces = max(1, math.ceil(gap_m / MAX_EDGE_METERS))
            for piece in range(1, pieces):
                fraction = piece / pieces
                expanded_ids.append(f"split:{way['id']}:{index}:{piece}")
                expanded_points.append((
                    first[0] + (second[0] - first[0]) * fraction,
                    first[1] + (second[1] - first[1]) * fraction,
                ))
                expanded_anchors.append(True)
            expanded_ids.append(node_ids[index])
            expanded_points.append(second)
            expanded_anchors.append(anchor_flags[index])

        node_ids, points, anchor_flags = expanded_ids, expanded_points, expanded_anchors
        parts = []
        start_index = 0
        traveled = 0.0
        for index in range(1, len(points)):
            segment_m = haversine_m(points[index - 1], points[index])
            if traveled and traveled + segment_m > MAX_EDGE_METERS:
                parts.append((start_index, index - 1))
                start_index = index - 1
                traveled = 0.0
            traveled += segment_m
            if anchor_flags[index] or traveled >= MAX_EDGE_METERS or index == len(points) - 1:
                parts.append((start_index, index))
                start_index = index
                traveled = 0.0

        name = tags.get("name:en") or tags.get("name") or f"Unnamed {highway}"
        road_class = OSM_ROAD_CLASSES[highway]
        oneway = oneway_value in {"yes", "1", "true", "-1"}
        for part_index, (start, end) in enumerate(parts):
            first_id, last_id = node_ids[start], node_ids[end]
            for node_id in (first_id, last_id):
                if node_id not in nodes:
                    coordinate = coordinates.get(node_id, points[start if node_id == first_id else end])
                    lat, lng = coordinate
                    road_names = sorted(node_road_names.get(node_id, ()))
                    nodes[node_id] = {
                        "id": node_id,
                        "name": (
                            f"Road continuation {node_id}"
                            if node_id.startswith("split:")
                            else " / ".join(road_names[:2]) + " junction"
                            if road_names
                            else f"Intersection {node_id}"
                        ),
                        "lat": lat,
                        "lng": lng,
                    }
            geometry = points[start : end + 1]
            distance_km = sum(
                haversine_m(first, second) / 1000
                for first, second in zip(geometry, geometry[1:])
            )
            edges.append({
                "id": f"osmway:{way['id']}:{part_index}",
                "osm_way_id": str(way["id"]),
                "name": name,
                "from": first_id,
                "to": last_id,
                "oneway": oneway,
                "distance_km": round(distance_km, 6),
                "road_class": road_class,
                "width_class": road_width(highway, tags),
                "speed_limit_kmh": numeric_speed(tags),
                "geometry": [[lat, lng] for lat, lng in geometry],
            })

    return {
        "data_note": "Street data and speeds from OpenStreetMap; coordinates are approximate.",
        "nodes": list(nodes.values()),
        "edges": edges,
    }


def parse_osm_places(elements: list[dict], nodes: list[dict]) -> list[dict]:
    """Categorize OSM places and snap each one to a nearby graph junction."""
    places = []
    cell_m = 200
    origin_lat = min((node["lat"] for node in nodes), default=0.0)
    origin_lng = min((node["lng"] for node in nodes), default=0.0)
    longitude_scale = 111320 * math.cos(math.radians(origin_lat))
    node_cells: dict[tuple[int, int], list[dict]] = {}
    for node in nodes:
        key = (
            int((node["lng"] - origin_lng) * longitude_scale / cell_m),
            int((node["lat"] - origin_lat) * 111320 / cell_m),
        )
        node_cells.setdefault(key, []).append(node)

    for element in elements:
        tags = element.get("tags", {})
        amenity = tags.get("amenity")
        shop = tags.get("shop")
        category = AMENITY_CATEGORIES.get(amenity)
        if category is None and shop in SHOP_VALUES:
            category = "shop"
        if category is None:
            continue

        name = tags.get("name:en") or tags.get("name")
        if not name and category not in UNNAMED_CATEGORIES:
            continue
        point = element if element.get("type") == "node" else element.get("center", {})
        if "lat" not in point or "lon" not in point:
            continue
        lat, lng = float(point["lat"]), float(point["lon"])
        cell_x = int((lng - origin_lng) * longitude_scale / cell_m)
        cell_y = int((lat - origin_lat) * 111320 / cell_m)
        nearby_nodes = [
            node
            for x in range(cell_x - 3, cell_x + 4)
            for y in range(cell_y - 3, cell_y + 4)
            for node in node_cells.get((x, y), ())
        ]
        nearest = min(
            nearby_nodes,
            key=lambda node: haversine_m((lat, lng), (node["lat"], node["lng"])),
            default=None,
        )
        if nearest is None:
            continue
        snap_distance = haversine_m((lat, lng), (nearest["lat"], nearest["lng"]))
        if snap_distance > 300:
            continue
        places.append({
            "osm_id": f"{element.get('type')}:{element['id']}",
            "name": name or f"Unnamed {category}",
            "category": category,
            "lat": lat,
            "lng": lng,
            "node_id": nearest["id"],
            "snap_distance_m": round(snap_distance, 1),
            "phone": tags.get("contact:phone") or tags.get("phone"),
            "opening_hours": tags.get("opening_hours"),
        })
    return places


def compressed_json(data: dict) -> bytes:
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", compresslevel=9, mtime=0) as zipped:
        zipped.write(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return output.getvalue()


def fit_cache_size(graph_data: dict) -> tuple[dict, bytes, int]:
    compressed = compressed_json(graph_data)
    dropped = 0
    if len(compressed) > MAX_CACHE_BYTES:
        kept_edges = [edge for edge in graph_data["edges"] if edge["road_class"] != "street"]
        dropped = len(graph_data["edges"]) - len(kept_edges)
        used_nodes = {edge[key] for edge in kept_edges for key in ("from", "to")}
        graph_data = {
            **graph_data,
            "edges": kept_edges,
            "nodes": [node for node in graph_data["nodes"] if node["id"] in used_nodes],
        }
        compressed = compressed_json(graph_data)
    if len(compressed) > MAX_CACHE_BYTES:
        raise RuntimeError(
            "Compressed graph still exceeds 25 MB; shrink OSM_BBOX in app/config.py."
        )
    return graph_data, compressed, dropped


def main() -> None:
    bbox = dict(OSM_BBOX)
    print(f"Downloading OpenStreetMap data for {bbox}")
    road_data = fetch_overpass(build_query(bbox, "roads"))
    graph_data = parse_osm_roads(road_data["elements"])
    if not graph_data["edges"]:
        raise RuntimeError("Overpass returned no supported road ways for this box.")

    place_data = fetch_overpass(build_query(bbox, "places"))
    places = parse_osm_places(place_data["elements"], graph_data["nodes"])
    graph_data, compressed, dropped = fit_cache_size(graph_data)
    OSM_GRAPH_FILE.parent.mkdir(parents=True, exist_ok=True)
    OSM_GRAPH_FILE.write_bytes(compressed)
    OSM_PLACES_FILE.write_text(
        json.dumps(places, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )

    if dropped:
        print(f"Cache size required dropping {dropped} street edges to stay below 25 MB.")
    print(
        f"Built {OSM_GRAPH_FILE.name}: {len(graph_data['nodes'])} nodes, "
        f"{len(graph_data['edges'])} edges, {len(places)} places "
        f"({len(compressed) / 1024 / 1024:.2f} MB compressed)."
    )


if __name__ == "__main__":
    try:
        main()
    except (requests.RequestException, RuntimeError, ValueError) as error:
        print(f"OSM graph build failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
