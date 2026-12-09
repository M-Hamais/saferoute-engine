from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.graph import Edge, Node, RoadGraph
from app.main import app
from app.models import Incident


@pytest.fixture
def graph():
    return RoadGraph.load()


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    def override_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr("app.main.initialize_database", lambda: None)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_lahore_graph_has_expected_size_and_positive_distances(graph):
    assert len(graph.nodes) == 20
    assert len(graph.edges) == 29
    assert all(edge.distance_km > 0 for edge in graph.edges)


def test_dijkstra_finds_shortest_path_on_tiny_graph():
    nodes = {
        key: Node(key, key, 0, index * 0.01)
        for index, key in enumerate(("a", "b", "c"))
    }
    direct = Edge("direct", "direct", "a", "c", False, 5)
    first = Edge("first", "first", "a", "b", False, 1)
    second = Edge("second", "second", "b", "c", False, 1)
    result = RoadGraph(nodes, [direct, first, second]).shortest_path("a", "c")
    assert result is not None
    assert result[0] == ["a", "b", "c"]
    assert result[2] == 2


def _report_closure(client, road_id):
    response = client.post("/incidents", json={
        "road_id": road_id, "type": "closure", "severity": 5, "description": "Test closure"
    })
    assert response.status_code == 201
    return response.json()["id"]


def test_closure_reroutes_and_resolving_restores_original(client):
    request = {"origin": "liberty", "destination": "gpo", "alternatives": 0}
    original = client.post("/route", json=request).json()["best_route"]
    assert original["road_ids"]
    incident_id = _report_closure(client, original["road_ids"][0])
    rerouted = client.post("/route", json=request).json()["best_route"]
    assert rerouted["node_ids"] != original["node_ids"]
    assert rerouted["differs_from_no_incident_route"] is True
    assert client.delete(f"/incidents/{incident_id}").status_code == 200
    restored = client.post("/route", json=request).json()["best_route"]
    assert restored["node_ids"] == original["node_ids"]


def test_expired_incident_is_ignored_and_marked_expired(client):
    create = client.post("/incidents", json={
        "road_id": "liberty-kalma", "type": "closure", "severity": 5,
        "description": "Already expired",
        "expires_at": (datetime.utcnow() - timedelta(minutes=1)).isoformat(),
    })
    assert create.status_code == 201
    incident_id = create.json()["id"]
    result = client.get("/incidents?status=expired")
    assert result.status_code == 200
    assert result.json()[0]["id"] == incident_id
    assert result.json()[0]["status"] == "expired"


def test_all_roads_blocked_returns_409(client, graph):
    for edge in graph.edges:
        _report_closure(client, edge.id)
    response = client.post("/route", json={
        "origin": "liberty", "destination": "gpo", "alternatives": 0
    })
    assert response.status_code == 409
    assert "No route is available" in response.json()["detail"]


def test_unknown_node_returns_404_and_same_node_is_zero_length(client):
    unknown = client.post("/route", json={"origin": "missing", "destination": "gpo"})
    assert unknown.status_code == 404
    same = client.post("/route", json={"origin": "liberty", "destination": "liberty"})
    assert same.status_code == 200
    route = same.json()["best_route"]
    assert route["node_ids"] == ["liberty"]
    assert route["road_ids"] == []
    assert route["total_distance_km"] == 0


def test_accident_increases_cost_without_blocking_road(client):
    request = {"origin": "liberty", "destination": "kalma", "alternatives": 0}
    baseline = client.post("/route", json=request).json()["best_route"]
    _ = client.post("/incidents", json={
        "road_id": "liberty-kalma", "type": "accident", "severity": 1,
        "description": "Minor crash",
    })
    affected = client.post("/route", json=request)
    assert affected.status_code == 200
    route = affected.json()["best_route"]
    assert "liberty-kalma" in route["road_ids"]
    assert route["total_cost"] > baseline["total_cost"]


def test_invalid_input_returns_422(client):
    response = client.post("/route", json={
        "origin": "liberty", "destination": "gpo", "alternatives": 4
    })
    assert response.status_code == 422
