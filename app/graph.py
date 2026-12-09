import heapq
import json
import math
from dataclasses import dataclass
from typing import Iterable

from fastapi import Request

from app.config import ROADS_FILE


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


class RoadGraph:
    def __init__(self, nodes: dict[str, Node], edges: list[Edge]):
        self.nodes = nodes
        self.edges = edges
        self.adjacency: dict[str, list[tuple[str, Edge]]] = {node_id: [] for node_id in nodes}
        for edge in edges:
            self.adjacency[edge.from_node].append((edge.to_node, edge))
            if not edge.oneway:
                self.adjacency[edge.to_node].append((edge.from_node, edge))

    @staticmethod
    def haversine_km(a: Node, b: Node) -> float:
        earth_radius_km = 6371.0
        lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
        delta_lat = lat2 - lat1
        delta_lng = math.radians(b.lng - a.lng)
        value = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
        )
        return 2 * earth_radius_km * math.asin(math.sqrt(value))

    @classmethod
    def load(cls, path=ROADS_FILE) -> "RoadGraph":
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        nodes = {
            raw["id"]: Node(raw["id"], raw["name"], raw["lat"], raw["lng"])
            for raw in data["nodes"]
        }
        edges = []
        for raw in data["edges"]:
            start, end = nodes[raw["from"]], nodes[raw["to"]]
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
                )
            )
        return cls(nodes, edges)

    def shortest_path(
        self,
        origin: str,
        destination: str,
        costs: dict[str, float] | None = None,
        blocked: set[str] | None = None,
        extra_costs: dict[str, float] | None = None,
    ) -> tuple[list[str], list[Edge], float] | None:
        distances, previous = self.shortest_paths(origin, costs, blocked, extra_costs)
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
    return request.app.state.road_graph
