
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.orm_models import TaskRecord, TaskResultRecord
from app.runs.models import AgentRun, AgentRunPage
from app.tasks.models import TaskStatus


class SqlAlchemyAgentRunQueryRepository:
    """Read-optimized product projection; Task/Result remain write sources."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_for_actor(
        self,
        actor_id: str,
        *,
        status: TaskStatus | None,
        limit: int,
        offset: int,
    ) -> AgentRunPage:
        filters = [
            TaskRecord.actor_id == actor_id,
            TaskRecord.name == "agent.run",
        ]
        if status is not None:
            filters.append(TaskRecord.status == status)

        rows = self._session.execute(
            select(TaskRecord, TaskResultRecord)
            .outerjoin(
                TaskResultRecord,
                TaskResultRecord.task_id == TaskRecord.id,
            )
            .where(*filters)
            .order_by(TaskRecord.created_at.desc(), TaskRecord.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        total = int(
            self._session.scalar(
                select(func.count())
                .select_from(TaskRecord)
                .where(*filters)
            )
            or 0
        )
        return AgentRunPage(
            items=[_to_agent_run(task, result) for task, result in rows],
            total=total,
            limit=limit,
            offset=offset,
        )


def _to_agent_run(
    task: TaskRecord,
    result: TaskResultRecord | None,
) -> AgentRun:
    question = task.payload.get("query")
    if not isinstance(question, str) or question == "":
        raise ValueError("Agent Run task payload has no valid query")
    requested_thread_id = task.payload.get("thread_id")
    return AgentRun(
        id=task.id,
        status=task.status,
        question=question,
        trace_id=task.trace_id,
        thread_id=(
            result.thread_id
            if result is not None
            else requested_thread_id
            if isinstance(requested_thread_id, str)
            else None
        ),
        answer=result.final_answer if result is not None else None,
        total_tokens=result.total_tokens if result is not None else 0,
        approval_request=(
            result.approval_request
            if result is not None
            and task.status is TaskStatus.WAITING_APPROVAL
            else None
        ),
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


__all__ = ["SqlAlchemyAgentRunQueryRepository"]
