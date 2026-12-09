from datetime import datetime

from sqlalchemy.orm import Session

from app.config import INCIDENT_PENALTIES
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
            # SQLite returns naive datetimes; normalize aware values for comparison.
            if expires_at.tzinfo is not None:
                expires_at = expires_at.replace(tzinfo=None)
            if expires_at <= now:
                incident.status = "expired"
    db.commit()
    return [incident for incident in incidents if incident.status == "active"]


def incident_costs(incidents: list[Incident], graph: RoadGraph) -> tuple[dict[str, float], set[str]]:
    multipliers: dict[str, float] = {}
    blocked: set[str] = set()
    valid_roads = {edge.id for edge in graph.edges}
    for incident in incidents:
        if incident.road_id not in valid_roads:
            continue
        if incident.type == "closure":
            blocked.add(incident.road_id)
        else:
            multiplier = INCIDENT_PENALTIES[incident.type](incident.severity)
            multipliers[incident.road_id] = max(multipliers.get(incident.road_id, 1.0), multiplier)
    costs = {
        edge.id: edge.distance_km * multipliers.get(edge.id, 1.0)
        for edge in graph.edges
    }
    return costs, blocked


def _route_data(
    graph: RoadGraph,
    node_ids: list[str],
    edges: list[Edge],
    cost: float,
    incidents: list[Incident],
    differs: bool,
) -> dict:
    route_road_ids = {edge.id for edge in edges}
    affecting = sorted({
        incident.id for incident in incidents if incident.road_id in route_road_ids
    })
    return {
        "node_ids": node_ids,
        "node_names": [graph.nodes[node_id].name for node_id in node_ids],
        "road_ids": [edge.id for edge in edges],
        "total_distance_km": round(sum(edge.distance_km for edge in edges), 3),
        "total_cost": round(cost, 3),
        "incident_ids": affecting,
        "differs_from_no_incident_route": differs,
    }


def calculate_routes(
    graph: RoadGraph,
    db: Session,
    origin: str,
    destination: str,
    alternatives_count: int,
) -> dict:
    incidents = active_incidents(db)
    costs, blocked = incident_costs(incidents, graph)
    baseline = graph.shortest_path(origin, destination)
    if origin == destination:
        empty = _route_data(graph, [origin], [], 0.0, incidents, False)
        return {"best_route": empty, "alternatives": []}

    result = graph.shortest_path(origin, destination, costs=costs, blocked=blocked)
    if result is None:
        return None
    node_ids, edges, route_cost = result
    baseline_ids = baseline[0] if baseline else []
    best = _route_data(graph, node_ids, edges, route_cost, incidents, node_ids != baseline_ids)

    alternatives = []
    seen = {tuple(node_ids)}
    penalized_edges: set[str] = set()
    for _ in range(alternatives_count):
        penalized_edges.update(edge.id for edge in edges)
        used_penalties = {
            edge.id: max(costs.get(edge.id, edge.distance_km), edge.distance_km) * 2.0
            for edge in graph.edges
            if edge.id in penalized_edges
        }
        alternate = graph.shortest_path(
            origin,
            destination,
            costs=costs,
            blocked=blocked,
            extra_costs=used_penalties,
        )
        if alternate is None or tuple(alternate[0]) in seen:
            break
        alt_nodes, alt_edges, alt_cost = alternate
        seen.add(tuple(alt_nodes))
        alternatives.append(
            _route_data(
                graph, alt_nodes, alt_edges, alt_cost, incidents, alt_nodes != baseline_ids
            )
        )
        edges = alt_edges

    return {"best_route": best, "alternatives": alternatives}
