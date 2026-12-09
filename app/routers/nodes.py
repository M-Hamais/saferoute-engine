from fastapi import APIRouter, Depends, Query

from app.config import MAX_NEAREST_NODE_DISTANCE_KM
from app.graph import Node, RoadGraph, get_graph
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
    # Measure from the supplied coordinate using the same haversine formula as road lengths.
    location = Node(id="query", name="query", lat=lat, lng=lng)
    nearest = min(graph.nodes.values(), key=lambda node: graph.haversine_km(location, node))
    distance = graph.haversine_km(location, nearest)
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
    summary="Search intersection names",
    description="Case-insensitive partial match. An empty query returns no results.",
)
def search_nodes(
    q: str = Query(default="", examples=["Liberty"]),
    graph: RoadGraph = Depends(get_graph),
) -> list[dict]:
    query = q.strip().casefold()
    if not query:
        return []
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
