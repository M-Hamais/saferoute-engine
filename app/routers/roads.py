from fastapi import APIRouter, Depends

from app.graph import RoadGraph, get_graph
from app.schemas import RoadsOut

router = APIRouter(tags=["roads"])


@router.get("/roads", response_model=RoadsOut, summary="Get the Lahore road network")
def get_roads(graph: RoadGraph = Depends(get_graph)) -> dict:
    return {
        "nodes": [vars(node) for node in graph.nodes.values()],
        "edges": [
            {
                "id": edge.id,
                "name": edge.name,
                "from": edge.from_node,
                "to": edge.to_node,
                "oneway": edge.oneway,
                "distance_km": round(edge.distance_km, 3),
                "road_class": edge.road_class,
                "width_class": edge.width_class,
                "speed_limit_kmh": edge.speed_limit_kmh,
            }
            for edge in graph.edges
        ],
    }
