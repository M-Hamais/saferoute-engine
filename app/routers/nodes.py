from fastapi import APIRouter, Depends, Query

from app.config import MAX_NEAREST_NODE_DISTANCE_KM
from app.graph import RoadGraph, get_graph
from app.schemas import NearestNodeOut, NodeOut

router = APIRouter(prefix="/nodes", tags=["nodes"])


@router.get(
    "/nearest",
    response_model=NearestNodeOut,
    summary="Find the nearest network intersection",
    description="Returns the nearest intersection and whether it is within the sample network radius.",
)
def nearest_node(
    lat: float = Query(..., ge=-90, le=90, examples=[31.5115]),
    lng: float = Query(..., ge=-180, le=180, examples=[74.344]),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    match = graph.snap_to_node(lat, lng, max_m=MAX_NEAREST_NODE_DISTANCE_KM * 1000)
    if match is None:
        nearest = min(
            graph.nodes.values(),
            key=lambda node: graph.haversine_points_km((lat, lng), (node.lat, node.lng)),
        )
        distance = graph.haversine_points_km((lat, lng), (nearest.lat, nearest.lng))
    else:
        nearest, distance_m = match
        distance = distance_m / 1000
    return {
        "id": nearest.id,
        "name": nearest.name,
        "lat": nearest.lat,
        "lng": nearest.lng,
        "distance_km": round(distance, 3),
        "within_network": distance <= MAX_NEAREST_NODE_DISTANCE_KM,
    }


@router.get(
    "/search",
    response_model=list[NodeOut],
    summary="Search road and intersection names",
    description="Returns up to eight distinct road names in OSM mode, or sample intersections in sample mode.",
)
def search_nodes(
    q: str = Query(default="", examples=["Liberty"]),
    graph: RoadGraph = Depends(get_graph),
) -> list[dict]:
    query = q.strip().casefold()
    if not query:
        return []
    if graph.source == "osm":
        results = []
        seen_names = set()
        for edge in graph.edges:
            if query not in edge.name.casefold() or edge.name.casefold() in seen_names:
                continue
            seen_names.add(edge.name.casefold())
            lat, lng = graph.edge_midpoint(edge)
            nearest = graph.snap_to_node(lat, lng, max_m=300)
            if nearest is None:
                continue
            node, _ = nearest
            results.append({
                "id": node.id,
                "name": edge.name,
                "lat": lat,
                "lng": lng,
            })
            if len(results) == 8:
                break
        return results
    return [
        {
            "id": node.id,
            "name": node.name,
            "lat": node.lat,
            "lng": node.lng,
        }
        for node in graph.nodes.values()
        if query in node.name.casefold()
    ][:8]
