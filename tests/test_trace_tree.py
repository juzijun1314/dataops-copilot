from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.observability.models import SpanRecord, SpanStatus
from app.observability.tree import build_trace_tree


def make_span(
    span_id: str,
    parent_span_id: str | None,
    offset: int,
) -> SpanRecord:
    started_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=offset)
    return SpanRecord(
        span_id=span_id,
        trace_id="trace-123",
        attempt_id=uuid4(),
        parent_span_id=parent_span_id,
        name=span_id,
        status=SpanStatus.SUCCESS,
        started_at=started_at,
        ended_at=started_at,
        duration_ms=0,
    )


def test_build_trace_tree_links_and_orders_children() -> None:
    root = make_span("root", None, 0)
    later_child = make_span("later", "root", 2)
    earlier_child = make_span("earlier", "root", 1)

    roots = build_trace_tree([later_child, root, earlier_child])

    assert [node.span.span_id for node in roots] == ["root"]
    assert [node.span.span_id for node in roots[0].children] == [
        "earlier",
        "later",
    ]


def test_build_trace_tree_promotes_missing_parent_to_orphan_root() -> None:
    orphan = make_span("orphan", "missing", 0)

    roots = build_trace_tree([orphan])

    assert [node.span.span_id for node in roots] == ["orphan"]
    assert roots[0].orphaned


def test_build_trace_tree_does_not_recurse_forever_on_cycle() -> None:
    first = make_span("first", "second", 0)
    second = make_span("second", "first", 1)

    roots = build_trace_tree([first, second])

    assert {node.span.span_id for node in roots} == {"first", "second"}
    assert all(node.orphaned for node in roots)
