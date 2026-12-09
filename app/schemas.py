from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    osm_way_id: str | None = None
    geometry: list[list[float]] = Field(default_factory=list)


class RoadsOut(BaseModel):
    nodes: list[NodeOut]
    edges: list[RoadOut]


class IncidentCreate(BaseModel):
    road_id: str | None = Field(default=None, examples=["liberty-kalma"])
    lat: float | None = Field(default=None, ge=-90, le=90, examples=[31.5115])
    lng: float | None = Field(default=None, ge=-180, le=180, examples=[74.344])
    type: IncidentType = Field(..., examples=["closure"])
    severity: int = Field(..., ge=1, le=5, examples=[4])
    description: str = Field(..., min_length=3, max_length=500, examples=["Road closed for emergency work"])
    expires_at: datetime | None = Field(default=None, examples=["2026-12-10T18:00:00"])

    @model_validator(mode="after")
    def validate_road_or_point(self):
        has_road = self.road_id is not None
        has_point = self.lat is not None or self.lng is not None
        if has_road == has_point or (has_point and (self.lat is None or self.lng is None)):
            raise ValueError("Provide either road_id or both lat and lng")
        return self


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
    road_name: str | None = None
    display_lat: float | None = None
    display_lng: float | None = None


class SnappedLocationOut(BaseModel):
    original_point: dict[str, float] | None = None
    snapped_node: NodeOut
    snap_distance_m: float


class RouteRequest(BaseModel):
    origin: str | None = Field(default=None, examples=["liberty"])
    destination: str | None = Field(default=None, examples=["gpo"])
    origin_lat: float | None = Field(default=None, ge=-90, le=90, examples=[31.5115])
    origin_lng: float | None = Field(default=None, ge=-180, le=180, examples=[74.344])
    destination_lat: float | None = Field(default=None, ge=-90, le=90, examples=[31.5658])
    destination_lng: float | None = Field(default=None, ge=-180, le=180, examples=[74.3141])
    alternatives: int = Field(default=2, ge=0, le=3, examples=[2])
    vehicle: VehicleType = Field(default="ambulance", examples=["ambulance"])
    allow_streets: bool = Field(default=True, examples=[True])

    @model_validator(mode="after")
    def validate_locations(self):
        _validate_location(self, "origin")
        _validate_location(self, "destination")
        return self


class TimeBudgetRequest(BaseModel):
    origin: str | None = Field(default=None, examples=["liberty"])
    destination: str | None = Field(default=None, examples=["gpo"])
    origin_lat: float | None = Field(default=None, ge=-90, le=90, examples=[31.5115])
    origin_lng: float | None = Field(default=None, ge=-180, le=180, examples=[74.344])
    destination_lat: float | None = Field(default=None, ge=-90, le=90, examples=[31.5658])
    destination_lng: float | None = Field(default=None, ge=-180, le=180, examples=[74.3141])
    minutes_available: float = Field(..., gt=0, le=240, examples=[15])
    vehicle: VehicleType = Field(default="ambulance", examples=["ambulance"])
    allow_streets: bool = Field(default=True, examples=[True])
    alternatives: int = Field(default=3, ge=0, le=3, examples=[3])

    @model_validator(mode="after")
    def validate_locations(self):
        _validate_location(self, "origin")
        _validate_location(self, "destination")
        return self


def _validate_location(payload, prefix: str) -> None:
    node_id = getattr(payload, prefix)
    lat = getattr(payload, f"{prefix}_lat")
    lng = getattr(payload, f"{prefix}_lng")
    has_coordinates = lat is not None or lng is not None
    if node_id and has_coordinates:
        raise ValueError(f"Provide {prefix} or {prefix}_lat/{prefix}_lng, not both")
    if not node_id and (lat is None or lng is None):
        raise ValueError(
            f"Provide {prefix} as a node id or both {prefix}_lat and {prefix}_lng"
        )

class RouteSegmentOut(BaseModel):
    road_id: str
    name: str
    road_class: RoadClass
    width_class: WidthClass
    distance_km: float
    time_seconds: float
    geometry: list[list[float]]


class RouteStepOut(BaseModel):
    instruction: str
    first_segment_index: int
    name: str
    road_class: RoadClass
    distance_km: float
    time_seconds: float
    geometry: list[list[float]]


class RouteOut(BaseModel):
    node_ids: list[str]
    node_names: list[str]
    road_ids: list[str]
    geometry: list[list[float]]
    segments: list[RouteSegmentOut]
    steps: list[RouteStepOut]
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
    origin_snap: SnappedLocationOut | None = None
    destination_snap: SnappedLocationOut | None = None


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
    origin_snap: SnappedLocationOut | None = None
    destination_snap: SnappedLocationOut | None = None


class ReachableNodeOut(NodeOut):
    minutes_to_reach: float


class ReachableResponse(BaseModel):
    nodes: list[ReachableNodeOut]
    count: int
    farthest_reachable_node: ReachableNodeOut
    origin_snap: SnappedLocationOut | None = None


class NearestPlaceOut(BaseModel):
    node_id: str
    name: str
    lat: float
    lng: float
    distance_km: float
    total_time_seconds: float
    estimated_minutes: float
    category: str | None = None
    snap_distance_m: float | None = None
