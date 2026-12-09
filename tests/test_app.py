from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.graph import Edge, Node, RoadGraph
from app.main import app
import app.main as main_module
from app.models import Incident
from app.routing import incident_costs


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
    assert len(graph.nodes) == 22
    assert len(graph.edges) == 52
    assert all(edge.distance_km > 0 for edge in graph.edges)
    assert all(edge.road_class in {"highway", "main", "street"} for edge in graph.edges)
    assert all(edge.width_class in {"narrow", "medium", "wide"} for edge in graph.edges)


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
    distances, previous = RoadGraph(nodes, [direct, first, second]).shortest_paths("a")
    assert distances["c"] == 2
    assert RoadGraph.path_from_predecessors("a", "c", distances, previous)[0] == ["a", "b", "c"]


def _report_closure(client, road_id):
    response = client.post("/incidents", json={
        "road_id": road_id, "type": "closure", "severity": 5, "description": "Test closure"
    })
    assert response.status_code == 201
    return response.json()["id"]


def test_root_redirects_to_map_and_existing_pages_work(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/map"
    assert client.get("/map").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/health").status_code == 200
    assert "/" not in client.get("/openapi.json").json()["paths"]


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
    graph = RoadGraph.load()
    road = next(edge for edge in graph.edges if edge.id == "liberty-kalma")
    baseline, baseline_blocked = incident_costs([], graph)
    incident = Incident(
        road_id=road.id, type="accident", severity=1,
        status="active", description="Minor crash",
    )
    affected, affected_blocked = incident_costs([incident], graph)
    assert road.id not in baseline_blocked
    assert road.id not in affected_blocked
    assert affected[road.id] > baseline[road.id]


def test_invalid_input_returns_422(client):
    response = client.post("/route", json={
        "origin": "liberty", "destination": "gpo", "alternatives": 4
    })
    assert response.status_code == 422


def _travel_graph(edges):
    nodes = {
        node_id: Node(node_id, node_id, 31.5, 74.3 + index * 0.01)
        for index, node_id in enumerate({name for edge in edges for name in (edge.from_node, edge.to_node)})
    }
    return RoadGraph(nodes, edges)


def test_short_trip_uses_street_and_long_trip_uses_highway():
    edges = [
        Edge("short-street", "Short street", "s", "near", False, 0.5, "street", "narrow"),
        Edge("main-a", "Main A", "s", "mid", False, 0.8, "main", "wide"),
        Edge("main-b", "Main B", "mid", "near", False, 0.8, "main", "wide"),
        Edge("long-highway", "Long highway", "s", "far", False, 12, "highway", "wide"),
        Edge("street-1", "Street 1", "near", "p1", False, 2.25, "street", "narrow"),
        Edge("street-2", "Street 2", "p1", "p2", False, 2.25, "street", "narrow"),
        Edge("street-3", "Street 3", "p2", "p3", False, 2.25, "street", "narrow"),
        Edge("street-4", "Street 4", "p3", "far", False, 2.25, "street", "narrow"),
    ]
    graph = _travel_graph(edges)
    costs, blocked = incident_costs([], graph, "car", allow_streets=True)
    short = graph.shortest_path("s", "near", costs=costs, blocked=blocked)
    long = graph.shortest_path("s", "far", costs=costs, blocked=blocked)
    assert short is not None and [edge.id for edge in short[1]] == ["short-street"]
    assert long is not None and [edge.id for edge in long[1]] == ["long-highway"]


def test_fire_truck_skips_narrow_street_while_motorcycle_can_use_it():
    edges = [
        Edge("narrow-street", "Narrow street", "a", "b", False, 0.5, "street", "narrow"),
        Edge("wide-main", "Wide main road", "a", "b", False, 1, "main", "medium"),
    ]
    graph = _travel_graph(edges)
    fire_costs, fire_blocked = incident_costs([], graph, "fire_truck")
    motorcycle_costs, motorcycle_blocked = incident_costs([], graph, "motorcycle")
    fire_route = graph.shortest_path("a", "b", costs=fire_costs, blocked=fire_blocked)
    motorcycle_route = graph.shortest_path("a", "b", costs=motorcycle_costs, blocked=motorcycle_blocked)
    assert fire_route is not None and [edge.id for edge in fire_route[1]] == ["wide-main"]
    assert motorcycle_route is not None and [edge.id for edge in motorcycle_route[1]] == ["narrow-street"]
    obstruction = Incident(
        road_id="narrow-street", type="obstruction", severity=5,
        status="active", description="Blocked lane",
    )
    obstructed_costs, _ = incident_costs([obstruction], graph, "motorcycle")
    assert obstructed_costs["narrow-street"] == motorcycle_costs["narrow-street"]
    closure = Incident(
        road_id="narrow-street", type="closure", severity=5,
        status="active", description="Closed road",
    )
    _, motorcycle_closures = incident_costs([closure], graph, "motorcycle")
    assert "narrow-street" in motorcycle_closures


@pytest.mark.parametrize(
    ("closed_id", "expected_id", "street_direct_distance", "main_direct_distance"),
    [
        ("street-direct", "main-via", 0.2, 2),
        ("main-direct", "main-via", 10, 0.5),
    ],
)
def test_closures_reroute_for_both_street_and_main_roads(
    closed_id, expected_id, street_direct_distance, main_direct_distance
):
    edges = [
        Edge("street-direct", "Street shortcut", "s", "d", False, street_direct_distance, "street", "narrow"),
        Edge("main-direct", "Main direct", "s", "d", False, main_direct_distance, "main", "wide"),
        Edge("street-via-a", "Street via A", "s", "m", False, 0.5, "street", "narrow"),
        Edge("street-via-b", "Street via B", "m", "d", False, 0.5, "street", "narrow"),
        Edge("main-via", "Main via", "s", "m", False, 0.5, "main", "wide"),
        Edge("main-via-b", "Main via B", "m", "d", False, 0.5, "main", "wide"),
    ]
    graph = _travel_graph(edges)
    closure = Incident(road_id=closed_id, type="closure", severity=5, status="active", description="Blocked")
    costs, blocked = incident_costs([closure], graph, allow_streets=True)
    route = graph.shortest_path("s", "d", costs=costs, blocked=blocked)
    assert route is not None
    assert expected_id in [edge.id for edge in route[1]]
    assert closed_id not in [edge.id for edge in route[1]]


def test_route_options_comparison_and_legacy_request_defaults(client):
    response = client.post("/route", json={"origin": "liberty", "destination": "gpo"})
    assert response.status_code == 200
    body = response.json()
    assert body["best_route"]["total_time_seconds"] == body["best_route"]["total_cost"]
    assert body["best_route"]["estimated_minutes"] >= 0
    assert body["best_route"]["straight_line_km"] > 0
    assert body["best_route"]["detour_factor"] >= 1.0
    assert body["alternatives"]
    assert all(
        route["straight_line_km"] > 0 and route["detour_factor"] >= 1.0
        for route in body["alternatives"]
    )
    assert body["comparison"]["time_saved_seconds"] >= 0
    assert "explanation" in body["comparison"]

    main_only = client.post("/route", json={
        "origin": "liberty", "destination": "gpo", "allow_streets": False
    })
    assert main_only.status_code == 200
    assert not any(segment["road_class"] == "street" for segment in main_only.json()["best_route"]["segments"])


def test_nearest_places_accept_vehicle_and_street_options(client):
    response = client.get(
        "/places/nearest?origin=liberty&vehicle=fire_truck&allow_streets=false"
    )
    assert response.status_code == 200
    places = response.json()
    assert places
    assert places[0]["estimated_minutes"] >= 0

    defaults = client.get("/places/nearest?origin=liberty")
    assert defaults.status_code == 200


def test_nearest_intersection_for_point_near_liberty(client):
    response = client.get("/nodes/nearest?lat=31.5115&lng=74.344")
    assert response.status_code == 200
    result = response.json()
    assert result["id"] == "liberty"
    assert result["distance_km"] == 0
    assert result["within_network"] is True


def test_nearest_intersection_outside_network(client):
    response = client.get("/nodes/nearest?lat=0&lng=0")
    assert response.status_code == 200
    assert response.json()["within_network"] is False


@pytest.mark.parametrize("coordinates", ["lat=91&lng=74", "lat=31&lng=181"])
def test_nearest_rejects_invalid_coordinates(client, coordinates):
    response = client.get(f"/nodes/nearest?{coordinates}")
    assert response.status_code == 422


def test_node_search_matches_case_insensitively_and_handles_no_matches(client):
    response = client.get("/nodes/search?q=liberty")
    assert response.status_code == 200
    assert any(node["id"] == "liberty" for node in response.json())

    empty = client.get("/nodes/search?q=not-a-lahore-intersection")
    assert empty.status_code == 200
    assert empty.json() == []
    assert client.get("/nodes/search").json() == []


def _budget_request(client, minutes, **overrides):
    payload = {
        "origin": "liberty",
        "destination": "gpo",
        "minutes_available": minutes,
    }
    payload.update(overrides)
    return client.post("/route/time-budget", json=payload)


def test_time_budget_feasible_and_tight_statuses(client):
    request = {"origin": "liberty", "destination": "gpo"}
    route = client.post("/route", json=request).json()["best_route"]
    fastest = route["total_time_seconds"] / 60

    enough = _budget_request(client, fastest + 5)
    assert enough.status_code == 200
    assert enough.json()["feasible"] is True
    assert enough.json()["slack_minutes"] > 0

    tight = _budget_request(client, fastest + 0.5)
    assert tight.status_code == 200
    assert tight.json()["status"] == "tight"


def test_time_budget_too_late_reports_lateness(client):
    response = _budget_request(client, 0.1)
    assert response.status_code == 200
    result = response.json()
    assert result["feasible"] is False
    assert result["status"] == "too_late"
    assert result["late_by_minutes"] == pytest.approx(
        result["fastest_minutes"] - result["minutes_available"], abs=0.11
    )


def test_time_budget_routes_fit_and_are_sorted_by_reliability(client):
    response = _budget_request(client, 60)
    assert response.status_code == 200
    routes = response.json()["routes_within_budget"]
    assert routes
    assert all(route["estimated_minutes"] <= 60 for route in routes)
    ordering = [
        (-route["reliability_score"], route["total_time_seconds"])
        for route in routes
    ]
    assert ordering == sorted(
        ordering
    )
    assert all(route["reliability_reason"] for route in routes)


def test_closure_can_make_a_time_budget_infeasible(client):
    request = {"origin": "liberty", "destination": "gpo", "alternatives": 0}
    original = client.post("/route", json=request).json()["best_route"]
    minutes = original["total_time_seconds"] / 60 + 0.01
    incident_id = _report_closure(client, original["road_ids"][0])

    response = _budget_request(client, minutes, alternatives=0)
    assert response.status_code == 200
    assert response.json()["feasible"] is False
    assert client.delete(f"/incidents/{incident_id}").status_code == 200


def test_time_budget_lists_every_vehicle_and_supports_same_node(client):
    response = _budget_request(client, 10)
    assert response.status_code == 200
    assert {option["vehicle"] for option in response.json()["vehicle_options"]} == {
        "ambulance", "fire_truck", "car", "motorcycle"
    }

    same = _budget_request(
        client, 1, origin="liberty", destination="liberty", alternatives=0
    )
    assert same.status_code == 200
    assert same.json()["feasible"] is True
    assert same.json()["fastest_minutes"] == 0
    assert same.json()["fastest_route"]["road_ids"] == []


def test_reachable_returns_nodes_within_budget_and_farthest_node(client):
    tiny = client.get("/reachable?origin=liberty&minutes=0.01")
    assert tiny.status_code == 200
    assert [node["id"] for node in tiny.json()["nodes"]] == ["liberty"]

    larger = client.get("/reachable?origin=liberty&minutes=20")
    assert larger.status_code == 200
    assert larger.json()["count"] > tiny.json()["count"]
    assert all(node["minutes_to_reach"] <= 20 for node in larger.json()["nodes"])
    assert larger.json()["farthest_reachable_node"] in larger.json()["nodes"]


def test_time_budget_and_reachable_reject_invalid_minutes(client):
    assert _budget_request(client, 0).status_code == 422
    assert _budget_request(client, 241).status_code == 422
    assert client.get("/reachable?origin=liberty&minutes=0").status_code == 422


def test_database_startup_failure_is_logged_and_nonfatal(monkeypatch):
    monkeypatch.setattr(main_module, "database_initialized_ok", False)
    monkeypatch.setattr(main_module, "last_startup_error", None)

    def fail_initialization():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(main_module, "initialize_database", fail_initialization)
    main_module.startup()
    assert main_module.database_initialized_ok is False
    assert "Database initialization failed" in main_module.last_startup_error


def test_health_stays_available_when_graph_is_missing(client, monkeypatch):
    class HealthyConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def execute(self, _statement):
            return None

    monkeypatch.setattr(main_module.engine, "connect", lambda: HealthyConnection())
    monkeypatch.setattr(main_module, "last_startup_error", "Road graph failed to load")
    monkeypatch.setattr(app.state, "road_graph", None)

    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "database_ok": True,
        "source": "sample",
        "graph_source": "sample",
        "nodes": 0,
        "edges": 0,
        "places": 0,
        "last_startup_error": "Road graph failed to load",
    }


def test_health_reports_database_failure_without_crashing(client, monkeypatch):
    def fail_connection():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(main_module.engine, "connect", fail_connection)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["database_ok"] is False
    assert "Database health check failed" in response.json()["last_startup_error"]
