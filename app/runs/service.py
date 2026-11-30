from hashlib import sha256
from uuid import UUID

from app.runs.models import AgentRun, AgentRunApproval, AgentRunCreate
from app.tasks.execution import TaskSubmissionService
from app.tasks.models import Task, TaskApproval, TaskCreate, TaskStatus
from app.tasks.service import TaskService
from app.runs.admission import AgentRunAdmission, UnlimitedAgentRunAdmission


class AgentRunService:
    """Translate product Run operations onto the durable Task subsystem."""

    def __init__(
        self,
        task_service: TaskService,
        submission_service: TaskSubmissionService,
        admission: AgentRunAdmission | None = None,
    ) -> None:
        self._task_service = task_service
        self._submission_service = submission_service
        self._admission = admission or UnlimitedAgentRunAdmission()

    def create(
        self,
        command: AgentRunCreate,
        *,
        actor_id: str,
    ) -> tuple[AgentRun, bool]:
        payload: dict[str, object] = {"query": command.question}
        if command.thread_id is not None:
            payload["thread_id"] = command.thread_id
        idempotency_key = _actor_scoped_idempotency_key(
            actor_id,
            command.idempotency_key,
        )
        with self._admission.serialize(actor_id):
            if idempotency_key is not None:
                existing = self._task_service.find_by_idempotency_key(
                    idempotency_key
                )
                if existing is not None:
                    return self._to_run(existing), False
            self._admission.ensure_capacity(actor_id)
            result = self._submission_service.submit(
                TaskCreate(
                    name="agent.run",
                    payload=payload,
                    idempotency_key=idempotency_key,
                ),
                actor_id=actor_id,
            )
        return self._to_run(result.task), result.created

    def get(self, run_id: UUID) -> AgentRun:
        return self._to_run(self._task_service.get(run_id))

    def get_task(self, run_id: UUID) -> Task:
        return self._task_service.get(run_id)

    def cancel(self, run_id: UUID) -> AgentRun:
        return self._to_run(self._task_service.cancel(run_id))

    def approve(
        self,
        run_id: UUID,
        command: AgentRunApproval,
    ) -> AgentRun:
        task = self._task_service.get(run_id)
        existing_decision = task.payload.get("approved")
        if isinstance(existing_decision, bool):
            existing_reason = task.payload.get("reason")
            if (
                existing_decision == command.approved
                and existing_reason == command.reason
            ):
                return self._to_run(task)
            raise AgentRunApprovalConflictError(
                "Agent Run approval has already been decided"
            )
        approved_task = self._task_service.approve(
            run_id,
            TaskApproval(
                approved=command.approved,
                reason=command.reason,
            ),
        )
        return self._to_run(approved_task)

    def _to_run(self, task: Task) -> AgentRun:
        result = self._task_service.get_result(task.id)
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


def _actor_scoped_idempotency_key(
    actor_id: str,
    client_key: str | None,
) -> str | None:
    if client_key is None:
        return None
    digest = sha256(f"{actor_id}\0{client_key}".encode()).hexdigest()
    return f"agent-run:{digest}"


class AgentRunApprovalConflictError(Exception):
    pass


__all__ = ["AgentRunApprovalConflictError", "AgentRunService"]
