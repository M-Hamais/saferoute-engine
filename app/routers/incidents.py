from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.graph import RoadGraph, get_graph
from app.models import Incident
from app.routing import active_incidents
from app.schemas import IncidentCreate, IncidentOut, IncidentStatus, IncidentUpdate

router = APIRouter(prefix="/incidents", tags=["incidents"])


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
) -> Incident:
    if payload.road_id not in {edge.id for edge in graph.edges}:
        raise HTTPException(status_code=404, detail=f"Unknown road_id: {payload.road_id}")
    incident = Incident(**payload.model_dump())
    db.add(incident)
    db.commit()
    db.refresh(incident)
    return incident


@router.get("", response_model=list[IncidentOut], summary="List incidents")
def list_incidents(
    status_filter: IncidentStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[Incident]:
    active_incidents(db)
    query = db.query(Incident)
    if status_filter is not None:
        query = query.filter(Incident.status == status_filter)
    return query.order_by(Incident.id).all()


@router.get("/{incident_id}", response_model=IncidentOut, summary="Get an incident")
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return _expire_if_needed(incident, db)


@router.patch("/{incident_id}", response_model=IncidentOut, summary="Update an incident")
def update_incident(
    incident_id: int,
    payload: IncidentUpdate,
    db: Session = Depends(get_db),
) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(incident, key, value)
    db.commit()
    db.refresh(incident)
    return _expire_if_needed(incident, db)


@router.delete(
    "/{incident_id}",
    response_model=IncidentOut,
    summary="Resolve an incident (soft delete)",
)
def resolve_incident(incident_id: int, db: Session = Depends(get_db)) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    incident.status = "resolved"
    db.commit()
    db.refresh(incident)
    return incident
