from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IncidentType = Literal["closure", "accident", "obstruction"]
IncidentStatus = Literal["active", "resolved", "expired"]
VehicleType = Literal["ambulance", "fire_truck", "car", "motorcycle"]
RoadClass = Literal["highway", "main", "street"]
WidthClass = Literal["narrow", "medium", "wide"]


class NodeOut(BaseModel):
    id: str
    name: str
    lat: float
    lng: float


class NearestNodeOut(NodeOut):
    distance_km: float
    within_network: bool


class RoadOut(BaseModel):
    id: str
    name: str
    from_node: str = Field(alias="from")
    to_node: str = Field(alias="to")
    oneway: bool
    distance_km: float
    road_class: RoadClass = "main"
    width_class: WidthClass = "wide"
    speed_limit_kmh: float | None = None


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
    vehicle: VehicleType = Field(default="ambulance", examples=["ambulance"])
    allow_streets: bool = Field(default=True, examples=[True])


class TimeBudgetRequest(BaseModel):
    origin: str = Field(..., examples=["liberty"])
    destination: str = Field(..., examples=["gpo"])
    minutes_available: float = Field(..., gt=0, le=240, examples=[15])
    vehicle: VehicleType = Field(default="ambulance", examples=["ambulance"])
    allow_streets: bool = Field(default=True, examples=[True])
    alternatives: int = Field(default=3, ge=0, le=3, examples=[3])


class RouteSegmentOut(BaseModel):
    road_id: str
    name: str
    road_class: RoadClass
    width_class: WidthClass
    distance_km: float
    time_seconds: float


class RouteOut(BaseModel):
    node_ids: list[str]
    node_names: list[str]
    road_ids: list[str]
    segments: list[RouteSegmentOut]
    total_distance_km: float
    straight_line_km: float
    detour_factor: float
    total_cost: float
    total_time_seconds: float
    estimated_minutes: float
    uses_streets: bool
    street_distance_km: float
    main_road_distance_km: float
    incident_ids: list[int]
    differs_from_no_incident_route: bool


class RouteComparisonOut(BaseModel):
    with_streets_minutes: float | None
    main_roads_only_minutes: float | None
    time_saved_seconds: float
    explanation: str


class RouteResponse(BaseModel):
    best_route: RouteOut
    alternatives: list[RouteOut]
    comparison: RouteComparisonOut


class BudgetRouteOut(RouteOut):
    slack_minutes: float
    reliability_score: int = Field(..., ge=0, le=100)
    reliability_reason: str


class VehicleTimeOption(BaseModel):
    vehicle: VehicleType
    fastest_minutes: float | None
    feasible: bool


class TimeBudgetResponse(BaseModel):
    feasible: bool
    minutes_available: float
    fastest_minutes: float
    slack_minutes: float
    late_by_minutes: float
    status: Literal["on_time", "tight", "too_late"]
    message: str
    routes_within_budget: list[BudgetRouteOut]
    fastest_route: RouteOut
    vehicle_options: list[VehicleTimeOption]
    suggestions: list[str]


class ReachableNodeOut(NodeOut):
    minutes_to_reach: float


class ReachableResponse(BaseModel):
    nodes: list[ReachableNodeOut]
    count: int
    farthest_reachable_node: ReachableNodeOut


class NearestPlaceOut(BaseModel):
    node_id: str
    name: str
    lat: float
    lng: float
    distance_km: float
    total_time_seconds: float
    estimated_minutes: float
