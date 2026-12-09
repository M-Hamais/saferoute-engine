from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IncidentType = Literal["closure", "accident", "obstruction"]
IncidentStatus = Literal["active", "resolved", "expired"]


class NodeOut(BaseModel):
    id: str
    name: str
    lat: float
    lng: float


class RoadOut(BaseModel):
    id: str
    name: str
    from_node: str = Field(serialization_alias="from")
    to_node: str = Field(serialization_alias="to")
    oneway: bool
    distance_km: float


class RoadsOut(BaseModel):
    nodes: list[NodeOut]
    edges: list[RoadOut]


class IncidentCreate(BaseModel):
    road_id: str = Field(..., examples=["liberty-kalma"])
    type: IncidentType = Field(..., examples=["closure"])
    severity: int = Field(..., ge=1, le=5, examples=[4])
    description: str = Field(..., min_length=3, max_length=500, examples=["Road closed for emergency work"])
    expires_at: datetime | None = Field(default=None, examples=["2026-12-10T18:00:00"])


class IncidentUpdate(BaseModel):
    severity: int | None = Field(default=None, ge=1, le=5)
    status: IncidentStatus | None = None
    expires_at: datetime | None = None


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    road_id: str
    type: IncidentType
    severity: int
    status: IncidentStatus
    description: str
    created_at: datetime
    expires_at: datetime | None


class RouteRequest(BaseModel):
    origin: str = Field(..., examples=["liberty"])
    destination: str = Field(..., examples=["gpo"])
    alternatives: int = Field(default=2, ge=0, le=3, examples=[2])


class RouteOut(BaseModel):
    node_ids: list[str]
    node_names: list[str]
    road_ids: list[str]
    total_distance_km: float
    total_cost: float
    incident_ids: list[int]
    differs_from_no_incident_route: bool


class RouteResponse(BaseModel):
    best_route: RouteOut
    alternatives: list[RouteOut]
