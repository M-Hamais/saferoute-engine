from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph import RoadGraph, get_graph
from app.models import Incident
from app.routing import active_incidents
from app.schemas import IncidentCreate, IncidentOut, IncidentStatus, IncidentUpdate

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _incident_response(incident: Incident, graph: RoadGraph) -> dict:
    data = IncidentOut.model_validate(incident).model_dump()
    edge = next((edge for edge in graph.edges if edge.id == incident.road_id), None)
    data["road_name"] = edge.name if edge else None
    return data


def _expire_if_needed(incident: Incident, db: Session) -> Incident:
    if incident.status == "active" and incident.expires_at is not None:
        expiry = incident.expires_at
        if expiry.tzinfo is not None:
            expiry = expiry.replace(tzinfo=None)
        if expiry <= datetime.utcnow():
            incident.status = "expired"
            db.commit()
            db.refresh(incident)
    return incident


@router.post(
    "",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Report a road incident",
)
def create_incident(
    payload: IncidentCreate,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    if payload.road_id is not None:
        edge = next((edge for edge in graph.edges if edge.id == payload.road_id), None)
        if edge is None:
            raise HTTPException(status_code=404, detail=f"Unknown road_id: {payload.road_id}")
        display_point = graph.edge_midpoint(edge)
    else:
        match = graph.snap_to_edge(payload.lat, payload.lng)
        if match is None:
            raise HTTPException(
                status_code=422,
                detail="No road within 200 m of this point",
            )
        edge, _ = match
        display_point = graph.edge_midpoint(edge)
    incident_data = payload.model_dump(exclude={"lat", "lng", "road_id"})
    incident = Incident(
        **incident_data,
        road_id=edge.id,
        display_lat=display_point[0],
        display_lng=display_point[1],
    )
    db.add(incident)
    db.commit()
    db.refresh(incident)
    return _incident_response(incident, graph)


@router.get("", response_model=list[IncidentOut], summary="List incidents")
def list_incidents(
    status_filter: IncidentStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> list[dict]:
    active_incidents(db)
    query = db.query(Incident)
    if status_filter is not None:
        query = query.filter(Incident.status == status_filter)
    return [_incident_response(item, graph) for item in query.order_by(Incident.id).all()]

@router.get("/{incident_id}", response_model=IncidentOut, summary="Get an incident")
def get_incident(
    incident_id: int,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return _incident_response(_expire_if_needed(incident, db), graph)


@router.patch("/{incident_id}", response_model=IncidentOut, summary="Update an incident")
def update_incident(
    incident_id: int,
    payload: IncidentUpdate,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(incident, key, value)
    db.commit()
    db.refresh(incident)
    return _incident_response(_expire_if_needed(incident, db), graph)


@router.delete(
    "/{incident_id}",
    response_model=IncidentOut,
    summary="Resolve an incident (soft delete)",
)
def resolve_incident(
    incident_id: int,
    db: Session = Depends(get_db),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    incident.status = "resolved"
    db.commit()
    db.refresh(incident)
    return _incident_response(incident, graph)
