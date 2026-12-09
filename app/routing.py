from datetime import datetime

from sqlalchemy.orm import Session

from app.config import (
    DEFAULT_SPEEDS_KMH,
    INCIDENT_PENALTIES,
    JUNCTION_DELAY_SECONDS,
    RELIABILITY_WEIGHTS,
    VEHICLE_PROFILES,
    WIDTH_ORDER,
)
from app.graph import Edge, RoadGraph
from app.models import Incident


def _utc_now() -> datetime:
    return datetime.utcnow()


def active_incidents(db: Session) -> list[Incident]:
    incidents = db.query(Incident).filter(Incident.status == "active").all()
    now = _utc_now()
    for incident in incidents:
        expires_at = incident.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is not None:
                expires_at = expires_at.replace(tzinfo=None)
            if expires_at <= now:
                incident.status = "expired"
    db.commit()
    return [incident for incident in incidents if incident.status == "active"]


def base_travel_time_seconds(edge: Edge, vehicle: str) -> float:
    """Estimate time from road speed, vehicle speed multiplier, and junction delay."""
    profile = VEHICLE_PROFILES[vehicle]
    speed = (edge.speed_limit_kmh or DEFAULT_SPEEDS_KMH[edge.road_class]) * profile["speed_multiplier"]
    return edge.distance_km / speed * 3600 + JUNCTION_DELAY_SECONDS[edge.road_class]


def incident_costs(
    incidents: list[Incident],
    graph: RoadGraph,
    vehicle: str = "ambulance",
    allow_streets: bool = True,
) -> tuple[dict[str, float], set[str]]:
    """Build travel-time edge weights and collect roads Dijkstra must skip."""
    profile = VEHICLE_PROFILES[vehicle]
    minimum_width = WIDTH_ORDER[profile["minimum_width"]]
    multipliers: dict[str, float] = {}
    blocked: set[str] = set()
    valid_roads = {edge.id for edge in graph.edges}

    for incident in incidents:
        if incident.road_id not in valid_roads:
            continue
        if incident.type == "closure":
            blocked.add(incident.road_id)
        elif incident.type == "obstruction" and profile["ignore_obstruction_penalties"]:
            continue
        else:
            penalty = INCIDENT_PENALTIES[incident.type](incident.severity)
            multipliers[incident.road_id] = max(
                multipliers.get(incident.road_id, 1.0), penalty
            )

    costs = {}
    for edge in graph.edges:
        costs[edge.id] = base_travel_time_seconds(edge, vehicle) * multipliers.get(edge.id, 1.0)
        if WIDTH_ORDER.get(edge.width_class, -1) < minimum_width:
            blocked.add(edge.id)
        if not allow_streets and edge.road_class == "street":
            blocked.add(edge.id)
    return costs, blocked


def _route_data(
    graph: RoadGraph,
    node_ids: list[str],
    edges: list[Edge],
    costs: dict[str, float],
    incidents: list[Incident],
    differs: bool,
    vehicle: str,
) -> dict:
    road_ids = {edge.id for edge in edges}
    profile = VEHICLE_PROFILES[vehicle]
    affecting = sorted({
        incident.id
        for incident in incidents
        if incident.road_id in road_ids
        and not (
            incident.type == "obstruction"
            and profile["ignore_obstruction_penalties"]
        )
    })
    total_time = sum(costs[edge.id] for edge in edges)
    street_distance = sum(edge.distance_km for edge in edges if edge.road_class == "street")
    main_distance = sum(edge.distance_km for edge in edges if edge.road_class != "street")
    straight_line = graph.haversine_km(
        graph.nodes[node_ids[0]], graph.nodes[node_ids[-1]]
    )
    route_distance = sum(edge.distance_km for edge in edges)
    segments = []
    route_geometry: list[list[float]] = []
    for index, edge in enumerate(edges):
        points = list(graph.geometry_for(edge))
        if edge.from_node != node_ids[index]:
            points.reverse()
        segment_geometry = [[lat, lng] for lat, lng in points]
        if route_geometry and segment_geometry:
            route_geometry.extend(segment_geometry[1:])
        else:
            route_geometry.extend(segment_geometry)
        segments.append({
            "road_id": edge.id,
            "name": edge.name,
            "road_class": edge.road_class,
            "width_class": edge.width_class,
            "distance_km": round(edge.distance_km, 3),
            "time_seconds": round(costs[edge.id], 1),
            "geometry": segment_geometry,
        })
    if not route_geometry:
        node = graph.nodes[node_ids[0]]
        route_geometry = [[node.lat, node.lng]]

    steps = []
    for segment_index, segment in enumerate(segments):
        if steps and steps[-1]["name"] == segment["name"]:
            steps[-1]["distance_km"] = round(
                steps[-1]["distance_km"] + segment["distance_km"], 3
            )
            steps[-1]["time_seconds"] = round(
                steps[-1]["time_seconds"] + segment["time_seconds"], 1
            )
            steps[-1]["geometry"].extend(segment["geometry"][1:])
        else:
            steps.append({
                "first_segment_index": segment_index,
                "name": segment["name"],
                "road_class": segment["road_class"],
                "distance_km": segment["distance_km"],
                "time_seconds": segment["time_seconds"],
                "geometry": list(segment["geometry"]),
            })
    for step in steps:
        step["instruction"] = (
            f"Continue on {step['name']} for {step['distance_km']:.1f} km"
        )
    return {
        "node_ids": node_ids,
        "node_names": [graph.nodes[node_id].name for node_id in node_ids],
        "road_ids": [edge.id for edge in edges],
        "geometry": route_geometry,
        "segments": segments,
        "steps": steps,
        "total_distance_km": round(route_distance, 3),
        "straight_line_km": round(straight_line, 3),
        "detour_factor": round(
            max(1.0, route_distance / straight_line) if straight_line else 1.0,
            2,
        ),
        "total_cost": round(total_time, 1),
        "total_time_seconds": round(total_time, 1),
        "estimated_minutes": round(total_time / 60, 1),
        "uses_streets": street_distance > 0,
        "street_distance_km": round(street_distance, 3),
        "main_road_distance_km": round(main_distance, 3),
        "incident_ids": affecting,
        "differs_from_no_incident_route": differs,
    }


def _find_path(
    graph: RoadGraph,
    origin: str,
    destination: str,
    incidents: list[Incident],
    vehicle: str,
    allow_streets: bool,
) -> tuple[tuple[list[str], list[Edge], float] | None, dict[str, float], set[str]]:
    costs, blocked = incident_costs(incidents, graph, vehicle, allow_streets)
    result = graph.shortest_path(origin, destination, costs=costs, blocked=blocked)
    return result, costs, blocked


def _comparison(
    graph: RoadGraph,
    origin: str,
    destination: str,
    vehicle: str,
    current_result: tuple[list[str], list[Edge], float],
    costs: dict[str, float],
    base_blocked: set[str],
    allow_streets: bool,
) -> dict:
    street_ids = {edge.id for edge in graph.edges if edge.road_class == "street"}
    if allow_streets:
        street_result = current_result
        street_costs = costs
        main_result = graph.shortest_path(
            origin,
            destination,
            costs=costs,
            blocked=base_blocked | street_ids,
        )
        main_costs = costs
    else:
        main_result = current_result
        main_costs = costs
        street_result = graph.shortest_path(
            origin,
            destination,
            costs=costs,
            blocked=base_blocked,
        )
        street_costs = costs
    street_seconds = (
        sum(street_costs[edge.id] for edge in street_result[1])
        if street_result else None
    )
    main_seconds = (
        sum(main_costs[edge.id] for edge in main_result[1])
        if main_result else None
    )

    if main_seconds is None:
        saved = 0.0
        explanation = "Main roads only are blocked; a street route is needed."
    elif street_seconds is not None and street_seconds < main_seconds:
        saved = main_seconds - street_seconds
        shortcut = next(
            (edge.name for edge in street_result[1] if edge.road_class == "street"),
            "a local street",
        )
        saved_minutes = round(saved / 60)
        saved_text = f"{saved_minutes} min" if saved_minutes else f"{round(saved)} sec"
        explanation = f"Street shortcut via {shortcut} saves {saved_text} because the trip is short."
    else:
        saved = 0.0
        explanation = "Main roads are faster for this longer trip."

    return {
        "with_streets_minutes": round(street_seconds / 60, 1) if street_seconds is not None else None,
        "main_roads_only_minutes": round(main_seconds / 60, 1) if main_seconds is not None else None,
        "time_saved_seconds": round(max(0.0, saved), 1),
        "explanation": explanation,
    }


def calculate_routes(
    graph: RoadGraph,
    db: Session,
    origin: str,
    destination: str,
    alternatives_count: int,
    vehicle: str = "ambulance",
    allow_streets: bool = True,
) -> dict | None:
    incidents = active_incidents(db)
    return calculate_routes_with_incidents(
        graph, origin, destination, alternatives_count, incidents,
        vehicle, allow_streets,
    )


def calculate_routes_with_incidents(
    graph: RoadGraph,
    origin: str,
    destination: str,
    alternatives_count: int,
    incidents: list[Incident],
    vehicle: str = "ambulance",
    allow_streets: bool = True,
    include_comparison: bool = True,
) -> dict | None:
    """Calculate route choices using one consistent snapshot of active incidents."""
    costs, base_blocked = incident_costs(incidents, graph, vehicle, True)
    blocked = set(base_blocked)
    if not allow_streets:
        blocked.update(edge.id for edge in graph.edges if edge.road_class == "street")
    result = graph.shortest_path(origin, destination, costs=costs, blocked=blocked)
    if result is None:
        return None

    baseline_costs, baseline_blocked = incident_costs([], graph, vehicle, True)
    if not allow_streets:
        baseline_blocked.update(
            edge.id for edge in graph.edges if edge.road_class == "street"
        )
    baseline = graph.shortest_path(
        origin, destination, costs=baseline_costs, blocked=baseline_blocked
    )
    baseline_ids = baseline[0] if baseline else []
    node_ids, edges, _ = result
    best = _route_data(
        graph, node_ids, edges, costs, incidents, node_ids != baseline_ids, vehicle
    )

    alternatives = []
    seen = {tuple(node_ids)}
    penalized_edges: set[str] = set()
    for _ in range(alternatives_count):
        penalized_edges.update(edge.id for edge in edges)
        extra_costs = {
            edge.id: costs[edge.id] * 2.0
            for edge in graph.edges
            if edge.id in penalized_edges
        }
        alternate = graph.shortest_path(
            origin,
            destination,
            costs=costs,
            blocked=blocked,
            extra_costs=extra_costs,
        )
        if alternate is None or tuple(alternate[0]) in seen:
            break
        alt_nodes, alt_edges, _ = alternate
        seen.add(tuple(alt_nodes))
        alternatives.append(
            _route_data(
                graph, alt_nodes, alt_edges, costs, incidents,
                alt_nodes != baseline_ids, vehicle,
            )
        )
        edges = alt_edges

    response = {
        "best_route": best,
        "alternatives": alternatives,
    }
    if include_comparison:
        response["comparison"] = _comparison(
            graph,
            origin,
            destination,
            vehicle,
            result,
            costs,
            base_blocked,
            allow_streets,
        )
    return response


def nearest_places(
    graph: RoadGraph,
    db: Session,
    origin: str,
    vehicle: str,
    allow_streets: bool,
    limit: int,
) -> list[dict]:
    """Rank reachable sample intersections by estimated travel time from origin."""
    incidents = active_incidents(db)
    costs, blocked = incident_costs(incidents, graph, vehicle, allow_streets)
    distances, previous = graph.shortest_paths(origin, costs=costs, blocked=blocked)
    places = []
    if graph.places:
        for place in graph.places:
            node_id = place["node_id"]
            if node_id not in graph.nodes or node_id == origin:
                continue
            result = graph.path_from_predecessors(origin, node_id, distances, previous)
            if result is None:
                continue
            _, edges, _ = result
            seconds = distances[node_id]
            places.append({
                "node_id": node_id,
                "name": place["name"],
                "lat": place["lat"],
                "lng": place["lng"],
                "distance_km": round(sum(edge.distance_km for edge in edges), 3),
                "total_time_seconds": round(seconds, 1),
                "estimated_minutes": round(seconds / 60, 1),
                "category": place.get("category"),
                "snap_distance_m": place.get("snap_distance_m"),
            })
        return sorted(
            places,
            key=lambda place: place["total_time_seconds"],
        )[:limit]

    for node_id, node in graph.nodes.items():
        if node_id == origin:
            continue
        result = graph.path_from_predecessors(origin, node_id, distances, previous)
        if result is None:
            continue
        _, edges, _ = result
        seconds = distances[node_id]
        places.append({
            "node_id": node.id,
            "name": node.name,
            "lat": node.lat,
            "lng": node.lng,
            "distance_km": round(sum(edge.distance_km for edge in edges), 3),
            "total_time_seconds": round(seconds, 1),
            "estimated_minutes": round(seconds / 60, 1),
        })
    return sorted(places, key=lambda place: place["total_time_seconds"])[:limit]


def reliability_for_route(route: dict, minutes_available: float) -> tuple[int, str]:
    """Score slack, active incidents, street exposure, and junction count."""
    weights = RELIABILITY_WEIGHTS
    slack = max(0.0, float(route["slack_minutes"]))
    budget = max(float(minutes_available), 0.001)
    slack_deduction = weights["low_slack"] * (1 - min(slack / budget, 1))
    incident_deduction = weights["incident"] * len(route["incident_ids"])
    distance = float(route["total_distance_km"])
    street_share = float(route["street_distance_km"]) / distance if distance else 0.0
    street_deduction = weights["street_share"] * street_share
    junctions = max(0, len(route["node_ids"]) - 2)
    junction_deduction = weights["junction"] * junctions
    score = round(max(0, min(100, 100 - slack_deduction - incident_deduction
                            - street_deduction - junction_deduction)))

    reasons = []
    if slack_deduction >= 10:
        reasons.append("limited time slack")
    if route["incident_ids"]:
        reasons.append(f"{len(route['incident_ids'])} active incident(s)")
    if street_share >= 0.5:
        reasons.append("high street use")
    if junctions >= 3:
        reasons.append("several junctions")
    reason = "; ".join(reasons) if reasons else "Good time slack with few route risks"
    return score, reason
