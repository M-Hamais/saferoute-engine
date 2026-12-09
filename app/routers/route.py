from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import MAX_REACHABLE_POINTS, VEHICLE_PROFILES
from app.database import get_db
from app.graph import RoadGraph, get_graph
from app.routing import (
    active_incidents,
    calculate_routes,
    calculate_routes_with_incidents,
    incident_costs,
    reliability_for_route,
)
from app.schemas import (
    ReachableResponse,
    RouteRequest,
    RouteResponse,
    TimeBudgetRequest,
    TimeBudgetResponse,
    VehicleType,
)

router = APIRouter(tags=["routing"])


def _resolve_location(
    graph: RoadGraph,
    node_id: str | None,
    lat: float | None,
    lng: float | None,
) -> tuple[str, dict]:
    if node_id is not None:
        node = graph.nodes.get(node_id)
        if node is None:
            raise HTTPException(status_code=404, detail=f"Unknown node id: {node_id}")
        return node.id, {
            "original_point": None,
            "snapped_node": {
                "id": node.id, "name": node.name, "lat": node.lat, "lng": node.lng,
            },
            "snap_distance_m": 0.0,
        }

    match = graph.snap_to_node(lat, lng)
    if match is None:
        raise HTTPException(
            status_code=422,
            detail="No road within 300 m of this point",
        )
    node, distance_m = match
    return node.id, {
        "original_point": {"lat": lat, "lng": lng},
        "snapped_node": {
            "id": node.id, "name": node.name, "lat": node.lat, "lng": node.lng,
        },
        "snap_distance_m": round(distance_m, 1),
    }


@router.post("/route", response_model=RouteResponse, summary="Calculate an incident-aware route")
def get_route(
    payload: RouteRequest,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    origin, origin_snap = _resolve_location(
        graph, payload.origin, payload.origin_lat, payload.origin_lng
    )
    destination, destination_snap = _resolve_location(
        graph, payload.destination, payload.destination_lat, payload.destination_lng
    )
    result = calculate_routes(
        graph,
        db,
        origin,
        destination,
        payload.alternatives,
        payload.vehicle,
        payload.allow_streets,
    )
    if result is None:
        raise HTTPException(
            status_code=409,
            detail="No route is available because all connecting roads are blocked",
        )
    return {
        **result,
        "origin_snap": origin_snap,
        "destination_snap": destination_snap,
    }


@router.post(
    "/route/time-budget",
    response_model=TimeBudgetResponse,
    summary="Check route options against a time budget",
)
def get_time_budget(
    payload: TimeBudgetRequest,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    origin, origin_snap = _resolve_location(
        graph, payload.origin, payload.origin_lat, payload.origin_lng
    )
    destination, destination_snap = _resolve_location(
        graph, payload.destination, payload.destination_lat, payload.destination_lng
    )

    incidents = active_incidents(db)
    choices = calculate_routes_with_incidents(
        graph, origin, destination, payload.alternatives,
        incidents, payload.vehicle, payload.allow_streets,
    )
    if choices is None:
        raise HTTPException(
            status_code=409,
            detail="No route is available because all connecting roads are blocked",
        )

    fastest_route = choices["best_route"]
    fastest_minutes = fastest_route["total_time_seconds"] / 60
    slack = payload.minutes_available - fastest_minutes
    feasible = slack >= 0
    tight = feasible and (
        slack < payload.minutes_available * 0.2 or slack < 1
    )
    if not feasible:
        status_name = "too_late"
        message = (
            f"Not possible: the fastest route takes {fastest_minutes:.1f} min, "
            f"you would be {abs(slack):.1f} min late"
        )
    elif tight:
        status_name = "tight"
        message = f"Tight: only {slack:.1f} min to spare"
    else:
        status_name = "on_time"
        message = f"You can make it with {slack:.1f} min to spare"

    routes_within_budget = []
    for route_data in [choices["best_route"], *choices["alternatives"]]:
        route_minutes = route_data["total_time_seconds"] / 60
        route_slack = payload.minutes_available - route_minutes
        if route_slack < 0:
            continue
        route = dict(route_data)
        route["slack_minutes"] = round(route_slack, 1)
        score, reason = reliability_for_route(route, payload.minutes_available)
        route["reliability_score"] = score
        route["reliability_reason"] = reason
        routes_within_budget.append(route)
    routes_within_budget.sort(
        key=lambda route: (-route["reliability_score"], route["total_time_seconds"])
    )

    display_names = {
        "ambulance": "Ambulance",
        "fire_truck": "Fire truck",
        "car": "Car",
        "motorcycle": "Motorcycle",
    }
    vehicle_options = []
    for vehicle in VEHICLE_PROFILES:
        vehicle_route = calculate_routes_with_incidents(
            graph, origin, destination, 0,
            incidents, vehicle, payload.allow_streets, include_comparison=False,
        )
        if vehicle_route is None:
            vehicle_options.append({
                "vehicle": vehicle,
                "fastest_minutes": None,
                "feasible": False,
            })
            continue
        vehicle_minutes = vehicle_route["best_route"]["total_time_seconds"] / 60
        vehicle_options.append({
            "vehicle": vehicle,
            "fastest_minutes": round(vehicle_minutes, 1),
            "feasible": vehicle_minutes <= payload.minutes_available,
        })

    suggestions: list[str] = []
    if status_name != "on_time":
        faster_vehicles = [
            option for option in vehicle_options
            if option["vehicle"] != payload.vehicle and option["feasible"]
        ]
        if faster_vehicles:
            option = min(faster_vehicles, key=lambda item: item["fastest_minutes"])
            suggestions.append(
                f"Try {display_names[option['vehicle']]}; it could arrive in "
                f"{option['fastest_minutes']:.1f} min."
            )

        if not payload.allow_streets:
            with_streets = calculate_routes_with_incidents(
                graph, origin, destination, 0,
                incidents, payload.vehicle, True, include_comparison=False,
            )
            if with_streets is not None:
                street_minutes = with_streets["best_route"]["total_time_seconds"] / 60
                if street_minutes + 0.01 < fastest_minutes:
                    suggestions.append(
                        f"Allow streets to save about {fastest_minutes - street_minutes:.1f} min."
                    )

        no_incident_route = calculate_routes_with_incidents(
            graph, origin, destination, 0,
            [], payload.vehicle, payload.allow_streets, include_comparison=False,
        )
        if no_incident_route is not None:
            incident_delay = fastest_minutes - (
                no_incident_route["best_route"]["total_time_seconds"] / 60
            )
            if incident_delay > 0.05:
                suggestions.append(
                    f"Active incidents add about {incident_delay:.1f} min compared "
                    "with a no-incident route."
                )

    return {
        "feasible": feasible,
        "minutes_available": payload.minutes_available,
        "fastest_minutes": round(fastest_minutes, 1),
        "slack_minutes": round(slack, 1),
        "late_by_minutes": round(max(0, -slack), 1),
        "status": status_name,
        "message": message,
        "routes_within_budget": routes_within_budget,
        "fastest_route": fastest_route,
        "vehicle_options": vehicle_options,
        "suggestions": suggestions,
        "origin_snap": origin_snap,
        "destination_snap": destination_snap,
    }


@router.get(
    "/reachable",
    response_model=ReachableResponse,
    summary="Find intersections reachable within a time budget",
)
def get_reachable_nodes(
    origin: str | None = Query(default=None, examples=["liberty"]),
    origin_lat: float | None = Query(default=None, ge=-90, le=90),
    origin_lng: float | None = Query(default=None, ge=-180, le=180),
    minutes: float = Query(..., gt=0, le=240, examples=[10]),
    vehicle: VehicleType = Query(default="ambulance", examples=["ambulance"]),
    allow_streets: bool = Query(default=True, examples=[True]),
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    if (origin is None) == (origin_lat is None and origin_lng is None):
        raise HTTPException(
            status_code=422,
            detail="Provide origin as a node id or both origin_lat and origin_lng",
        )
    if origin is not None and (origin_lat is not None or origin_lng is not None):
        raise HTTPException(status_code=422, detail="Provide origin or coordinates, not both")
    if origin is None and (origin_lat is None or origin_lng is None):
        raise HTTPException(status_code=422, detail="Both origin_lat and origin_lng are required")
    origin, origin_snap = _resolve_location(graph, origin, origin_lat, origin_lng)

    costs, blocked = incident_costs(active_incidents(db), graph, vehicle, allow_streets)
    distances, _ = graph.shortest_paths(origin, costs=costs, blocked=blocked)
    reachable_nodes = []
    for node_id, seconds in distances.items():
        minutes_to_reach = seconds / 60
        if minutes_to_reach <= minutes:
            node = graph.nodes[node_id]
            reachable_nodes.append({
                "id": node.id,
                "name": node.name,
                "lat": node.lat,
                "lng": node.lng,
                "minutes_to_reach": round(minutes_to_reach, 1),
                "_seconds": seconds,
            })
    farthest = max(reachable_nodes, key=lambda node: node["_seconds"])
    reachable_nodes.sort(key=lambda node: (node["_seconds"], node["name"]))
    if len(reachable_nodes) > MAX_REACHABLE_POINTS:
        last_index = len(reachable_nodes) - 1
        indices = {
            round(index * last_index / (MAX_REACHABLE_POINTS - 1))
            for index in range(MAX_REACHABLE_POINTS)
        }
        reachable_nodes = [node for index, node in enumerate(reachable_nodes) if index in indices]
    nodes = [
        {key: value for key, value in node.items() if key != "_seconds"}
        for node in sorted(
            reachable_nodes,
            key=lambda node: (node["minutes_to_reach"], node["name"]),
        )
    ]
    return {
        "nodes": nodes,
        "count": len(nodes),
        "farthest_reachable_node": {
            key: value for key, value in farthest.items() if key != "_seconds"
        },
        "origin_snap": origin_snap,
    }
