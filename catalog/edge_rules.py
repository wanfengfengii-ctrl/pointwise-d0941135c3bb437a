from catalog.terminals import BusinessError, canonical_pair


def _edge(index, pair):
    left, right = canonical_pair(index, pair)
    if left == right:
        raise BusinessError(422, '接线须连接不同端子。')
    return left, right


def build_allowed_edges(index, pairs):
    if not isinstance(pairs, (tuple, list)):
        raise BusinessError(422, '可接边须为端子对列表。')
    return sorted({_edge(index, pair) for pair in pairs})


def require_allowed_edge(index, allowed_edges, pair):
    edge = _edge(index, pair)
    if edge not in allowed_edges:
        raise BusinessError(422, f'本修订不许可接线 {edge[0]}–{edge[1]}。')
    return edge
