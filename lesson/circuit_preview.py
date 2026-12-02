from catalog.connectivity import build_adjacency, has_path


def preview_instruction(content):
    neighbors = build_adjacency(content['plan_edges'])
    return [{'pair': list(pair), 'continuity': int(has_path(neighbors, *pair))}
            for pair in content['measurement_pairs']]
