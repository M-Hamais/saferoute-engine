import os

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import MAP_FILE
from app.database import Base, SessionLocal, engine, get_db
from app.graph import RoadGraph
from app.models import Incident
from app.routers import incidents, nodes, places, roads, route

graph = RoadGraph.load()
app = FastAPI(
    title="SafeRoute API",
    description="Incident-aware route intelligence for a sample Lahore road network.",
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
    if os.getenv("SAFEROUTE_SEED_DEMO", "true").lower() not in {"1", "true", "yes"}:
        return
    with SessionLocal() as db:
        if db.query(Incident).count() == 0:
            db.add_all(
                [
                    Incident(
                        road_id="liberty-kalma",
                        type="accident",
                        severity=2,
                        status="active",
                        description="Sample minor collision near Liberty Chowk",
                    ),
                    Incident(
                        road_id="gpo-faisal",
                        type="obstruction",
                        severity=2,
                        status="active",
                        description="Sample lane obstruction near Charing Cross",
                    ),
                ]
            )
            db.commit()


@app.on_event("startup")
def startup() -> None:
    initialize_database()


@app.get("/health", tags=["system"], summary="Check API health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "nodes": len(graph.nodes), "roads": len(graph.edges)}


@app.get("/map", include_in_schema=False)
def map_page() -> FileResponse:
    return FileResponse(MAP_FILE, media_type="text/html")
