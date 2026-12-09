import logging
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import inspect, text

from app.config import GRAPH_SOURCE, MAP_FILE
from app.database import Base, SessionLocal, engine
from app.graph import RoadGraph
from app.models import Incident
from app.routers import incidents, nodes, places, roads, route

logger = logging.getLogger(__name__)
last_startup_error: str | None = None
database_initialized_ok = False

try:
    graph = RoadGraph.load_configured()
except Exception as error:
    graph = None
    last_startup_error = f"Road graph failed to load: {type(error).__name__}: {error}"
    logger.exception("SafeRoute is starting without a road graph")

app = FastAPI(
    title="SafeRoute API",
    description="Incident-aware route intelligence for the cached Lahore OpenStreetMap graph or the sample graph.",
    version="1.0.0",
)
app.state.road_graph = graph
app.include_router(roads.router)
app.include_router(nodes.router)
app.include_router(places.router)
app.include_router(incidents.router)
app.include_router(route.router)


def initialize_database() -> None:
    Base.metadata.create_all(bind=engine)
    incident_columns = {
        column["name"] for column in inspect(engine).get_columns("incidents")
    }
    with engine.begin() as connection:
        for column_name in ("display_lat", "display_lng"):
            if column_name not in incident_columns:
                connection.execute(
                    text(f"ALTER TABLE incidents ADD COLUMN {column_name} FLOAT")
                )
    if os.getenv("SAFEROUTE_SEED_DEMO", "true").lower() not in {"1", "true", "yes"}:
        return
    if graph is None:
        return
    with SessionLocal() as db:
        if db.query(Incident).count() == 0:
            if graph.source == "sample":
                demo_incidents = [
                    Incident(
                        road_id="liberty-kalma",
                        type="accident",
                        severity=2,
                        status="active",
                        description="Sample minor collision near Liberty Chowk",
                        display_lat=31.51575,
                        display_lng=74.337,
                    ),
                    Incident(
                        road_id="gpo-faisal",
                        type="obstruction",
                        severity=2,
                        status="active",
                        description="Sample lane obstruction near Charing Cross",
                        display_lat=31.5639,
                        display_lng=74.325,
                    ),
                ]
            else:
                demo_incidents = []
                for lat, lng, description, incident_type in (
                    (31.5115, 74.3440, "Demo incident near Liberty Chowk", "accident"),
                    (31.5620, 74.3260, "Demo incident near Mall Road", "obstruction"),
                ):
                    match = graph.snap_to_edge(lat, lng)
                    if match is None:
                        print(
                            f"Could not seed incident near ({lat}, {lng}): "
                            "no road within 200 m.",
                            file=sys.stderr,
                        )
                        continue
                    edge, _ = match
                    midpoint = graph.edge_midpoint(edge)
                    demo_incidents.append(Incident(
                        road_id=edge.id,
                        type=incident_type,
                        severity=2,
                        status="active",
                        description=description,
                        display_lat=midpoint[0],
                        display_lng=midpoint[1],
                    ))
            db.add_all(demo_incidents)
            db.commit()


@app.on_event("startup")
def startup() -> None:
    global database_initialized_ok, last_startup_error
    try:
        initialize_database()
        database_initialized_ok = True
    except Exception as error:
        database_initialized_ok = False
        last_startup_error = (
            f"Database initialization failed: {type(error).__name__}: {error}"
        )
        logger.exception("SafeRoute database initialization failed; app will continue")


@app.get("/health", tags=["system"], summary="Check API health")
def health() -> dict:
    global last_startup_error
    database_ok = False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database_ok = database_initialized_ok
    except Exception as error:
        last_startup_error = (
            f"Database health check failed: {type(error).__name__}: {error}"
        )
        logger.exception("SafeRoute database health check failed")

    active_graph = app.state.road_graph
    graph_source = active_graph.source if active_graph is not None else GRAPH_SOURCE
    return {
        "status": "ok" if database_ok and active_graph is not None else "degraded",
        "database_ok": database_ok,
        "source": graph_source,
        "graph_source": graph_source,
        "nodes": len(active_graph.nodes) if active_graph is not None else 0,
        "edges": len(active_graph.edges) if active_graph is not None else 0,
        "places": len(active_graph.places) if active_graph is not None else 0,
        "last_startup_error": last_startup_error,
    }


@app.get("/map", include_in_schema=False)
def map_page() -> FileResponse:
    return FileResponse(MAP_FILE, media_type="text/html")


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/map", status_code=307)
