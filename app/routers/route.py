from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph import RoadGraph, get_graph
from app.routing import calculate_routes
from app.schemas import RouteRequest, RouteResponse

router = APIRouter(tags=["routing"])


@router.post("/route", response_model=RouteResponse, summary="Calculate an incident-aware route")
def get_route(
    payload: RouteRequest,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    for node_id in (payload.origin, payload.destination):
        if node_id not in graph.nodes:
            raise HTTPException(status_code=404, detail=f"Unknown node id: {node_id}")
    result = calculate_routes(
        graph,
        db,
        payload.origin,
        payload.destination,
        payload.alternatives,
        payload.vehicle,
        payload.allow_streets,
    )
    if result is None:
        raise HTTPException(
            status_code=409,
            detail="No route is available because all connecting roads are blocked",
        )
    return result
