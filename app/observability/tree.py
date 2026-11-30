from app.observability.models import SpanRecord, TraceSpanNode


def build_trace_tree(spans: list[SpanRecord]) -> list[TraceSpanNode]:
    """Project flat spans into a tree without rejecting incomplete traces."""
    spans_by_id = {span.span_id: span for span in spans}
    nodes = {
        span.span_id: TraceSpanNode(span=span)
        for span in spans
    }
    roots: list[TraceSpanNode] = []

    for span in spans:
        node = nodes[span.span_id]
        parent_id = span.parent_span_id
        if parent_id is None:
            roots.append(node)
            continue
        if parent_id not in nodes or _would_create_cycle(span, spans_by_id):
            node.orphaned = True
            roots.append(node)
            continue
        nodes[parent_id].children.append(node)

    _sort_nodes(roots)
    return roots


def _would_create_cycle(
    span: SpanRecord,
    spans_by_id: dict[str, SpanRecord],
) -> bool:
    visited = {span.span_id}
    parent_id = span.parent_span_id
    while parent_id is not None and parent_id in spans_by_id:
        if parent_id in visited:
            return True
        visited.add(parent_id)
        parent_id = spans_by_id[parent_id].parent_span_id
    return False


def _sort_nodes(nodes: list[TraceSpanNode]) -> None:
    nodes.sort(key=lambda node: (node.span.started_at, node.span.span_id))
    for node in nodes:
        _sort_nodes(node.children)
