"""Report suspicious sample-road geometry and route detours without changing data."""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.graph import RoadGraph
from app.routing import incident_costs


def main() -> None:
    graph = RoadGraph.load()
    impossible_edges = []
    long_edges = []
    connections = {node_id: 0 for node_id in graph.nodes}

    for edge in graph.edges:
        start = graph.nodes[edge.from_node]
        end = graph.nodes[edge.to_node]
        straight_line_km = graph.haversine_km(start, end)
        if edge.distance_km > 2.5 * straight_line_km:
            impossible_edges.append((edge, edge.distance_km, straight_line_km))
        if edge.distance_km > 3:
            long_edges.append((edge, edge.distance_km))
        connections[edge.from_node] += 1
        connections[edge.to_node] += 1

    print("Edges longer than 2.5x endpoint distance (impossible):")
    if impossible_edges:
        for edge, length, direct in impossible_edges:
            print(f"  {edge.id} ({edge.name}): {length:.2f} km / {direct:.2f} km direct")
    else:
        print("  none")

    print("\nEdges longer than 3 km:")
    if long_edges:
        for edge, length in sorted(long_edges, key=lambda item: -item[1]):
            start = graph.nodes[edge.from_node].name
            end = graph.nodes[edge.to_node].name
            print(f"  {edge.id} ({edge.name}; {start} -> {end}): {length:.2f} km")
    else:
        print("  none")

    print("\nNodes with fewer than 2 road connections:")
    low_degree = [
        (node_id, connections[node_id])
        for node_id in graph.nodes
        if connections[node_id] < 2
    ]
    if low_degree:
        for node_id, degree in low_degree:
            print(f"  {node_id} ({graph.nodes[node_id].name}): {degree}")
    else:
        print("  none")

    costs, blocked = incident_costs(
        [], graph, vehicle="ambulance", allow_streets=True
    )
    pairs = [
        (start, end)
        for index, start in enumerate(graph.nodes)
        for end in list(graph.nodes)[index + 1:]
    ]
    rng = random.Random(42)
    print("\nDetour factors for 10 random node pairs (fastest time route, no incidents):")
    for origin, destination in rng.sample(pairs, min(10, len(pairs))):
        result = graph.shortest_path(
            origin, destination, costs=costs, blocked=blocked
        )
        if result is None:
            print(f"  {origin} -> {destination}: no route")
            continue
        node_path, edges, _ = result
        distance = sum(edge.distance_km for edge in edges)
        direct = graph.haversine_km(
            graph.nodes[origin], graph.nodes[destination]
        )
        factor = distance / direct if direct else 1.0
        print(
            f"  {origin} -> {destination}: "
            f"{distance:.2f} km / {direct:.2f} km direct = {factor:.2f}x; "
            f"path: {' -> '.join(node_path)}"
        )


if __name__ == "__main__":
    main()
