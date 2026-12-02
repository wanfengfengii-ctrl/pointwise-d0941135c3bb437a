from catalog.connectivity import build_adjacency, has_path


def expected_continuity(actual_edges, pair):
    neighbors = build_adjacency(edge['pair'] for edge in actual_edges)
    return int(has_path(neighbors, *pair))
