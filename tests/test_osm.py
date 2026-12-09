import json
from pathlib import Path

from app.graph import Edge, Node, RoadGraph
from app.main import app
from scripts.build_osm_graph import parse_osm_roads


FIXTURE = Path(__file__).parent / "fixtures" / "mini_osm.json"


def _mini_graph():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    parsed = parse_osm_roads(data["elements"])
    nodes = {
        item["id"]: Node(item["id"], item["name"], item["lat"], item["lng"])
        for item in parsed["nodes"]
    }
    edges = [
        Edge(
            id=item["id"],
            name=item["name"],
            from_node=item["from"],
            to_node=item["to"],
            oneway=item["oneway"],
            distance_km=item["distance_km"],
            road_class=item["road_class"],
            width_class=item["width_class"],
            speed_limit_kmh=item["speed_limit_kmh"],
            osm_way_id=item["osm_way_id"],
            geometry=tuple(tuple(point) for point in item["geometry"]),
        )
        for item in parsed["edges"]
    ]
    return parsed, RoadGraph(nodes, edges, source="osm")


def test_osm_parser_merges_junctions_maps_classes_and_splits_long_edges():
    parsed, graph = _mini_graph()
    assert "3" in graph.nodes
    assert "30" not in graph.nodes

    merged = next(edge for edge in graph.edges if edge.osm_way_id == "101")
    assert merged.from_node == "3" and merged.to_node == "4"
    assert len(merged.geometry) == 4
    assert merged.road_class == "street"
    assert merged.width_class == "medium"

    reversed_way = [edge for edge in graph.edges if edge.osm_way_id == "100"]
    assert all(edge.oneway for edge in reversed_way)
    assert reversed_way[0].from_node == "3"
    assert reversed_way[0].road_class == "main"
    assert reversed_way[0].width_class == "wide"

    tertiary = next(edge for edge in graph.edges if edge.osm_way_id == "102")
    assert tertiary.name == "Canal Road"
    assert tertiary.road_class == "main"
    assert tertiary.width_class == "medium"

    long_edges = [edge for edge in graph.edges if edge.osm_way_id == "103"]
    assert len(long_edges) > 1
    assert max(edge.distance_km for edge in long_edges) <= 0.4
    assert len(parsed["edges"]) == len(graph.edges)


def test_coordinate_route_snaps_and_returns_osm_geometry(client, monkeypatch):
    _, graph = _mini_graph()
    monkeypatch.setattr(app.state, "road_graph", graph)
    origin = graph.nodes["3"]
    destination = graph.nodes["4"]
    response = client.post("/route", json={
        "origin_lat": origin.lat,
        "origin_lng": origin.lng,
        "destination_lat": destination.lat,
        "destination_lng": destination.lng,
        "alternatives": 0,
    })
    assert response.status_code == 200
    body = response.json()
    route = body["best_route"]
    assert body["origin_snap"]["snapped_node"]["id"] == "3"
    assert body["destination_snap"]["snapped_node"]["id"] == "4"
    assert route["geometry"][0] == [origin.lat, origin.lng]
    assert route["geometry"][-1] == [destination.lat, destination.lng]
    assert len(route["geometry"]) > len(route["node_ids"])
    assert route["segments"][0]["geometry"]
    assert route["steps"][0]["name"] == "Shared Street"


def test_coordinate_route_rejects_points_far_from_any_road(client):
    response = client.post("/route", json={
        "origin_lat": 0,
        "origin_lng": 0,
        "destination": "gpo",
        "alternatives": 0,
    })
    assert response.status_code == 422
    assert "No road within 300 m" in response.json()["detail"]


def test_incident_coordinates_snap_to_edge_and_reroute(client, monkeypatch):
    nodes = {
        "a": Node("a", "A", 31.5000, 74.3000),
        "b": Node("b", "B", 31.5000, 74.3050),
        "c": Node("c", "C", 31.5040, 74.3025),
    }
    graph = RoadGraph(nodes, [
        Edge(
            "direct", "Direct Road", "a", "b", False, 0.48,
            "main", "wide",
            geometry=((31.5000, 74.3000), (31.5000, 74.3025), (31.5000, 74.3050)),
        ),
        Edge("via-a", "North Road", "a", "c", False, 0.55, "main", "wide"),
        Edge("via-b", "South Road", "c", "b", False, 0.55, "main", "wide"),
    ], source="osm")
    monkeypatch.setattr(app.state, "road_graph", graph)

    baseline = client.post("/route", json={
        "origin": "a", "destination": "b", "alternatives": 0,
    }).json()["best_route"]
    assert baseline["road_ids"] == ["direct"]

    incident = client.post("/incidents", json={
        "lat": 31.5000,
        "lng": 74.3025,
        "type": "closure",
        "severity": 5,
        "description": "Closed for emergency work",
    })
    assert incident.status_code == 201
    assert incident.json()["road_id"] == "direct"
    assert incident.json()["road_name"] == "Direct Road"
    rerouted = client.post("/route", json={
        "origin": "a", "destination": "b", "alternatives": 0,
    }).json()["best_route"]
    assert rerouted["node_ids"] == ["a", "c", "b"]
