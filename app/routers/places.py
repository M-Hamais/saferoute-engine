from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph import RoadGraph, get_graph
from app.routing import nearest_places
from app.schemas import NearestPlaceOut, VehicleType

router = APIRouter(prefix="/places", tags=["places"])


@router.get(
    "/nearest",
    response_model=list[NearestPlaceOut],
    summary="Find nearby reachable intersections",
    description="Ranks cached places (or sample intersections) by estimated travel time from an origin.",
)
def get_nearest_places(
    origin: str | None = Query(default=None, examples=["liberty"]),
    origin_lat: float | None = Query(default=None, ge=-90, le=90),
    origin_lng: float | None = Query(default=None, ge=-180, le=180),
    vehicle: VehicleType = Query(default="ambulance", examples=["ambulance"]),
    allow_streets: bool = Query(default=True, examples=[True]),
    limit: int = Query(default=5, ge=1, le=10, examples=[5]),
    graph: RoadGraph = Depends(get_graph),
    db: Session = Depends(get_db),
) -> list[dict]:
    if origin is not None and (origin_lat is not None or origin_lng is not None):
        raise HTTPException(status_code=422, detail="Provide origin or coordinates, not both")
    if origin is None and (origin_lat is None or origin_lng is None):
        raise HTTPException(
            status_code=422,
            detail="Provide origin as a node id or both origin_lat and origin_lng",
        )
    if origin is not None:
        if origin not in graph.nodes:
            raise HTTPException(status_code=404, detail=f"Unknown node id: {origin}")
    else:
        snapped = graph.snap_to_node(origin_lat, origin_lng)
        if snapped is None:
            raise HTTPException(
                status_code=422,
                detail="No road within 300 m of this point",
            )
        origin = snapped[0].id
    return nearest_places(graph, db, origin, vehicle, allow_streets, limit)
