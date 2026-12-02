from collections import defaultdict


def build_adjacency(edges):
    neighbors = defaultdict(set)
    for left, right in edges:
        neighbors[left].add(right)
        neighbors[right].add(left)
    return dict(neighbors)


def has_path(neighbors, start, end):
    pending = [start]
    visited = {start}
    while pending:
        here = pending.pop()
        if here == end:
            return True
        for neighbor in neighbors.get(here, ()):
            if neighbor not in visited:
                visited.add(neighbor)
                pending.append(neighbor)
    return False
