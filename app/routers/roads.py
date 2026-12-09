from fastapi import APIRouter, Depends, HTTPException, Query

from app.config import MAX_ROADS_RESPONSE
from app.graph import RoadGraph, get_graph
from app.schemas import RoadsOut

router = APIRouter(tags=["roads"])


@router.get("/roads", response_model=RoadsOut, summary="Get the Lahore road network")
def get_roads(
    bbox: str | None = Query(default=None, examples=["31.48,74.27,31.60,74.40"]),
    classes: str = Query(default="highway,main", examples=["highway,main,street"]),
    graph: RoadGraph = Depends(get_graph),
) -> dict:
    allowed_classes = {"highway", "main", "street"}
    requested_classes = {value.strip() for value in classes.split(",") if value.strip()}
    if not requested_classes or not requested_classes.issubset(allowed_classes):
        raise HTTPException(
            status_code=422,
            detail="classes must be a comma-separated list of highway, main, or street",
        )

    bounds = None
    if bbox is not None:
        try:
            south, west, north, east = map(float, bbox.split(","))
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail="bbox must be south,west,north,east",
            ) from error
        if (
            not -90 <= south <= 90
            or not -90 <= north <= 90
            or not -180 <= west <= 180
            or not -180 <= east <= 180
            or south > north
            or west > east
        ):
            raise HTTPException(status_code=422, detail="Invalid bbox coordinates")
        bounds = (south, west, north, east)

    selected = []
    for edge in graph.edges:
        if edge.road_class not in requested_classes:
            continue
        points = graph.geometry_for(edge)
        if bounds is not None:
            south, west, north, east = bounds
            if (
                max(point[0] for point in points) < south
                or min(point[0] for point in points) > north
                or max(point[1] for point in points) < west
                or min(point[1] for point in points) > east
            ):
                continue
        selected.append(edge)
        if len(selected) == MAX_ROADS_RESPONSE:
            break
    used_node_ids = {
        node_id for edge in selected for node_id in (edge.from_node, edge.to_node)
    }
    return {
        "nodes": [
            vars(node) for node in graph.nodes.values()
            if node.id in used_node_ids
        ],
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
                "osm_way_id": edge.osm_way_id,
                "geometry": [list(point) for point in graph.geometry_for(edge)],
            }
            for edge in selected
        ],
    }
