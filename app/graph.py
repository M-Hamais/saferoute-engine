import heapq
import gzip
import json
import math
from dataclasses import dataclass
from typing import Iterable

from fastapi import HTTPException, Request

from app.config import (
    GRAPH_SOURCE,
    OSM_GRAPH_FILE,
    OSM_PLACES_FILE,
    PLACES_FILE,
    ROADS_FILE,
    SPATIAL_CELL_SIZE_M,
)


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    lat: float
    lng: float


@dataclass(frozen=True)
class Edge:
    id: str
    name: str
    from_node: str
    to_node: str
    oneway: bool
    distance_km: float
    road_class: str = "main"
    width_class: str = "wide"
    speed_limit_kmh: float | None = None
    osm_way_id: str | None = None
    geometry: tuple[tuple[float, float], ...] = ()


class RoadGraph:
    def __init__(
        self,
        nodes: dict[str, Node],
        edges: list[Edge],
        places: list[dict] | None = None,
        source: str = "sample",
    ):
        self.nodes = nodes
        self.edges = edges
        self.places = places or []
        self.source = source
        self.adjacency: dict[str, list[tuple[str, Edge]]] = {node_id: [] for node_id in nodes}
        for edge in edges:
            self.adjacency[edge.from_node].append((edge.to_node, edge))
            if not edge.oneway:
                self.adjacency[edge.to_node].append((edge.from_node, edge))
        self.spatial_index = GridSpatialIndex(self, SPATIAL_CELL_SIZE_M)

    @staticmethod
    def haversine_km(a: Node, b: Node) -> float:
        return RoadGraph.haversine_points_km((a.lat, a.lng), (b.lat, b.lng))

    @staticmethod
    def haversine_points_km(a: tuple[float, float], b: tuple[float, float]) -> float:
        earth_radius_km = 6371.0
        lat1, lat2 = math.radians(a[0]), math.radians(b[0])
        delta_lat = lat2 - lat1
        delta_lng = math.radians(b[1] - a[1])
        value = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
        )
        return 2 * earth_radius_km * math.asin(math.sqrt(value))

    @classmethod
    def load(cls, path=ROADS_FILE, places_path=PLACES_FILE) -> "RoadGraph":
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        nodes = {
            raw["id"]: Node(raw["id"], raw["name"], raw["lat"], raw["lng"])
            for raw in data["nodes"]
        }
        edges = []
        for raw in data["edges"]:
            start, end = nodes[raw["from"]], nodes[raw["to"]]
            geometry = raw.get("geometry") or [[start.lat, start.lng], [end.lat, end.lng]]
            edges.append(
                Edge(
                    id=raw["id"],
                    name=raw["name"],
                    from_node=start.id,
                    to_node=end.id,
                    oneway=raw["oneway"],
                    distance_km=cls.haversine_km(start, end),
                    road_class=raw.get("road_class", "main"),
                    width_class=raw.get("width_class", "wide"),
                    speed_limit_kmh=raw.get("speed_limit_kmh"),
                    osm_way_id=raw.get("osm_way_id"),
                    geometry=tuple((point[0], point[1]) for point in geometry),
                )
            )
        places = []
        if places_path.exists():
            with open(places_path, encoding="utf-8") as file:
                places = json.load(file)
        return cls(nodes, edges, places, source="sample")

    @classmethod
    def load_osm(
        cls,
        graph_path=OSM_GRAPH_FILE,
        places_path=OSM_PLACES_FILE,
    ) -> "RoadGraph":
        if not graph_path.exists() or not places_path.exists():
            raise FileNotFoundError(
                "OpenStreetMap cache is missing. Build it with: "
                "python scripts/build_osm_graph.py"
            )
        with gzip.open(graph_path, "rt", encoding="utf-8") as file:
            data = json.load(file)
        with open(places_path, encoding="utf-8") as file:
            raw_places = json.load(file)
        nodes = {
            str(raw["id"]): Node(
                str(raw["id"]), raw["name"], raw["lat"], raw["lng"]
            )
            for raw in data["nodes"]
        }
        edges = [
            Edge(
                id=str(raw["id"]),
                name=raw["name"],
                from_node=str(raw["from"]),
                to_node=str(raw["to"]),
                oneway=raw["oneway"],
                distance_km=raw["distance_km"],
                road_class=raw["road_class"],
                width_class=raw["width_class"],
                speed_limit_kmh=raw.get("speed_limit_kmh"),
                osm_way_id=str(raw["osm_way_id"]),
                geometry=tuple((point[0], point[1]) for point in raw["geometry"]),
            )
            for raw in data["edges"]
        ]
        return cls(nodes, edges, raw_places, source="osm")

    @classmethod
    def load_configured(cls) -> "RoadGraph":
        source = GRAPH_SOURCE
        if source == "sample":
            return cls.load()
        if source == "osm":
            return cls.load_osm()
        raise ValueError("GRAPH_SOURCE must be either 'osm' or 'sample'")

    def geometry_for(self, edge: Edge) -> tuple[tuple[float, float], ...]:
        if edge.geometry:
            return edge.geometry
        start, end = self.nodes[edge.from_node], self.nodes[edge.to_node]
        return ((start.lat, start.lng), (end.lat, end.lng))

    def snap_to_node(self, lat: float, lng: float, max_m: float = 300):
        return self.spatial_index.snap_to_node(lat, lng, max_m)

    def snap_to_edge(self, lat: float, lng: float, max_m: float = 200):
        return self.spatial_index.snap_to_edge(lat, lng, max_m)

    def edge_midpoint(self, edge: Edge) -> tuple[float, float]:
        points = self.geometry_for(edge)
        if len(points) < 2:
            return points[0]
        lengths = [
            self.haversine_points_km(a, b) * 1000
            for a, b in zip(points, points[1:])
        ]
        remaining = sum(lengths) / 2
        for index, length in enumerate(lengths):
            if remaining <= length:
                fraction = remaining / length if length else 0
                a, b = points[index], points[index + 1]
                return (
                    a[0] + (b[0] - a[0]) * fraction,
                    a[1] + (b[1] - a[1]) * fraction,
                )
            remaining -= length
        return points[-1]

    def shortest_path(
        self,
        origin: str,
        destination: str,
        costs: dict[str, float] | None = None,
        blocked: set[str] | None = None,
        extra_costs: dict[str, float] | None = None,
    ) -> tuple[list[str], list[Edge], float] | None:
        if origin == destination:
            return [origin], [], 0.0
        costs = costs or {}
        blocked = blocked or set()
        extra_costs = extra_costs or {}
        distances = {origin: 0.0}
        previous: dict[str, tuple[str, Edge]] = {}
        queue = [(0.0, origin)]
        while queue:
            current_cost, current = heapq.heappop(queue)
            if current_cost > distances.get(current, math.inf):
                continue
            # Dijkstra can stop as soon as the destination is finalized.
            if current == destination:
                break
            for neighbor, edge in self.adjacency[current]:
                if edge.id in blocked:
                    continue
                edge_cost = costs.get(edge.id, edge.distance_km) + extra_costs.get(edge.id, 0.0)
                candidate = current_cost + edge_cost
                if candidate < distances.get(neighbor, math.inf):
                    distances[neighbor] = candidate
                    previous[neighbor] = (current, edge)
                    heapq.heappush(queue, (candidate, neighbor))
        if destination not in distances:
            return None
        return self.path_from_predecessors(origin, destination, distances, previous)

    @staticmethod
    def path_from_predecessors(
        origin: str,
        destination: str,
        distances: dict[str, float],
        previous: dict[str, tuple[str, Edge]],
    ) -> tuple[list[str], list[Edge], float] | None:
        if math.isinf(distances[destination]):
            return None

        node_path = [destination]
        edge_path: list[Edge] = []
        current = destination
        while current != origin:
            parent, edge = previous[current]
            node_path.append(parent)
            edge_path.append(edge)
            current = parent
        node_path.reverse()
        edge_path.reverse()
        return node_path, edge_path, distances[destination]

    def shortest_paths(
        self,
        origin: str,
        costs: dict[str, float] | None = None,
        blocked: set[str] | None = None,
        extra_costs: dict[str, float] | None = None,
    ) -> tuple[dict[str, float], dict[str, tuple[str, Edge]]]:
        """Run one single-source Dijkstra and keep predecessors for all destinations."""
        costs = costs or {}
        blocked = blocked or set()
        extra_costs = extra_costs or {}
        distances = {node_id: math.inf for node_id in self.nodes}
        previous: dict[str, tuple[str, Edge]] = {}
        distances[origin] = 0.0
        queue = [(0.0, origin)]

        while queue:
            current_cost, current = heapq.heappop(queue)
            if current_cost > distances[current]:
                continue
            for neighbor, edge in self.adjacency[current]:
                if edge.id in blocked:
                    continue
                edge_cost = costs.get(edge.id, edge.distance_km) + extra_costs.get(edge.id, 0.0)
                candidate = current_cost + edge_cost
                if candidate < distances[neighbor]:
                    distances[neighbor] = candidate
                    previous[neighbor] = (current, edge)
                    heapq.heappush(queue, (candidate, neighbor))
        return distances, previous


def edge_ids(edges: Iterable[Edge]) -> list[str]:
    return [edge.id for edge in edges]


def get_graph(request: Request) -> RoadGraph:
    graph = request.app.state.road_graph
    if graph is None:
        raise HTTPException(
            status_code=503,
            detail="Road graph is unavailable; check the startup error and OSM cache.",
        )
    return graph


class GridSpatialIndex:
    """Small geographic grid that narrows node and edge snapping candidates."""

    def __init__(self, graph: RoadGraph, cell_size_m: int):
        self.graph = graph
        self.cell_size_m = cell_size_m
        if graph.nodes:
            self.origin_lat = min(node.lat for node in graph.nodes.values())
            self.origin_lng = min(node.lng for node in graph.nodes.values())
        else:
            self.origin_lat = self.origin_lng = 0.0
        self.longitude_scale = 111320 * math.cos(math.radians(self.origin_lat))
        self.node_cells: dict[tuple[int, int], list[str]] = {}
        self.edge_cells: dict[tuple[int, int], list[Edge]] = {}
        self._edge_ids: set[tuple[tuple[int, int], str]] = set()
        for node in graph.nodes.values():
            self.node_cells.setdefault(self._cell(node.lat, node.lng), []).append(node.id)
        for edge in graph.edges:
            points = graph.geometry_for(edge)
            for first, second in zip(points, points[1:]):
                low_cell = self._cell(min(first[0], second[0]), min(first[1], second[1]))
                high_cell = self._cell(max(first[0], second[0]), max(first[1], second[1]))
                for x in range(low_cell[0], high_cell[0] + 1):
                    for y in range(low_cell[1], high_cell[1] + 1):
                        key = (x, y)
                        marker = (key, edge.id)
                        if marker not in self._edge_ids:
                            self.edge_cells.setdefault(key, []).append(edge)
                            self._edge_ids.add(marker)

    def _cell(self, lat: float, lng: float) -> tuple[int, int]:
        x = math.floor((lng - self.origin_lng) * self.longitude_scale / self.cell_size_m)
        y = math.floor((lat - self.origin_lat) * 111320 / self.cell_size_m)
        return x, y

    def _nearby_cells(self, lat: float, lng: float, max_m: float):
        x, y = self._cell(lat, lng)
        radius = math.ceil(max_m / self.cell_size_m) + 1
        for cell_x in range(x - radius, x + radius + 1):
            for cell_y in range(y - radius, y + radius + 1):
                yield cell_x, cell_y

    def snap_to_node(self, lat: float, lng: float, max_m: float):
        candidates = {
            node_id
            for cell in self._nearby_cells(lat, lng, max_m)
            for node_id in self.node_cells.get(cell, ())
        }
        point = (lat, lng)
        nearest = None
        nearest_distance = math.inf
        for node_id in candidates:
            node = self.graph.nodes[node_id]
            distance = self.graph.haversine_points_km(point, (node.lat, node.lng)) * 1000
            if distance < nearest_distance:
                nearest, nearest_distance = node, distance
        if nearest is None or nearest_distance > max_m:
            return None
        return nearest, nearest_distance

    def snap_to_edge(self, lat: float, lng: float, max_m: float):
        candidates = {
            edge.id: edge
            for cell in self._nearby_cells(lat, lng, max_m)
            for edge in self.edge_cells.get(cell, ())
        }
        nearest = None
        nearest_distance = math.inf
        for edge in candidates.values():
            points = self.graph.geometry_for(edge)
            distance = min(
                _point_to_segment_m(lat, lng, first, second)
                for first, second in zip(points, points[1:])
            )
            if distance < nearest_distance:
                nearest, nearest_distance = edge, distance
        if nearest is None or nearest_distance > max_m:
            return None
        return nearest, nearest_distance


def _point_to_segment_m(
    lat: float,
    lng: float,
    first: tuple[float, float],
    second: tuple[float, float],
) -> float:
    """Approximate point-to-segment distance in a local meter coordinate system."""
    longitude_scale = 111320 * math.cos(math.radians(lat))
    point_x = (lng - first[1]) * longitude_scale
    point_y = (lat - first[0]) * 111320
    end_x = (second[1] - first[1]) * longitude_scale
    end_y = (second[0] - first[0]) * 111320
    length_squared = end_x * end_x + end_y * end_y
    fraction = 0.0 if not length_squared else max(
        0.0, min(1.0, (point_x * end_x + point_y * end_y) / length_squared)
    )
    delta_x = point_x - fraction * end_x
    delta_y = point_y - fraction * end_y
    return math.hypot(delta_x, delta_y)
