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
    description="Ranks the sample network's intersections from an origin by estimated travel time.",
)
def get_nearest_places(
    origin: str = Query(..., examples=["liberty"]),
    vehicle: VehicleType = Query(default="ambulance", examples=["ambulance"]),
    allow_streets: bool = Query(default=True, examples=[True]),
    limit: int = Query(default=5, ge=1, le=10, examples=[5]),
    graph: RoadGraph = Depends(get_graph),
    db: Session = Depends(get_db),
) -> list[dict]:
    if origin not in graph.nodes:
        raise HTTPException(status_code=404, detail=f"Unknown node id: {origin}")
    return nearest_places(graph, db, origin, vehicle, allow_streets, limit)
