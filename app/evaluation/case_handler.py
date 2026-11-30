import time
from typing import Any, Protocol
from uuid import UUID

from app.agents.langgraph_agent import (
    LangGraphAgentPausedResult,
    LangGraphAgentRunResult,
)
from app.agents.loop import AgentRunFailedError
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.results import (
    EvaluationCaseResult,
    EvaluationCaseResultConflictError,
    EvaluationCasePerformance,
    EvaluationCaseResultRepository,
)
from app.evaluation.runtime import EvaluationRuntimeResolver
from app.observability.models import TraceContext
from app.tasks.execution import HandlerSuccess, RetryableTaskError
from app.tasks.models import Task


class EvaluationAgent(Protocol):
    async def run(
        self,
        user_input: str,
        thread_id: str | None = None,
        user_id: str | None = None,
        trace_context: TraceContext | None = None,
    ) -> LangGraphAgentRunResult | LangGraphAgentPausedResult: ...


class EvaluationCaseTaskHandler:
    """Reload an immutable Golden Case, run the Agent, and save its verdict."""

    def __init__(
        self,
        agent: EvaluationAgent | None,
        dataset_service: EvaluationDatasetService,
        evaluator: AgentCaseEvaluator | None,
        result_repository: EvaluationCaseResultRepository,
        *,
        runtime_resolver: EvaluationRuntimeResolver | None = None,
    ) -> None:
        if runtime_resolver is None and (agent is None or evaluator is None):
            raise ValueError(
                "static agent/evaluator or runtime_resolver is required"
            )
        self._agent = agent
        self._dataset_service = dataset_service
        self._evaluator = evaluator
        self._result_repository = result_repository
        self._runtime_resolver = runtime_resolver

    async def execute(
        self,
        task: Task,
        trace_context: TraceContext,
    ) -> HandlerSuccess:
        if task.name != "evaluation.case":
            raise ValueError(
                f"evaluation handler cannot execute task type: {task.name}"
            )

        run_id = _required_uuid(task.payload, "evaluation_run_id")
        dataset_version_id = _required_uuid(task.payload, "dataset_version_id")
        case_key = _required_string(task.payload, "case_key")

        existing = self._result_repository.get(run_id, case_key)
        if existing is not None:
            if (
                existing.task_id != task.id
                or existing.dataset_version_id != dataset_version_id
            ):
                raise EvaluationCaseResultConflictError(run_id, case_key)
            return HandlerSuccess(result=existing.agent_result)

        # The queue message is only a durable pointer.  The versioned database
        # row is the source of truth for the question and every expectation.
        case = self._dataset_service.get_case(dataset_version_id, case_key)
        if self._runtime_resolver is None:
            agent = self._agent
            evaluator = self._evaluator
        else:
            runtime = self._runtime_resolver.resolve(run_id)
            agent = runtime.agent
            evaluator = runtime.evaluator
        if agent is None or evaluator is None:  # Narrow optional static types.
            raise RuntimeError("evaluation runtime is incomplete")
        total_started = time.perf_counter()
        try:
            agent_started = time.perf_counter()
            agent_result = await agent.run(
                user_input=case.question,
                thread_id=f"evaluation:{run_id}:{case_key}",
                trace_context=trace_context,
            )
            agent_duration_ms = (time.perf_counter() - agent_started) * 1000
            if isinstance(agent_result, LangGraphAgentPausedResult):
                raise RuntimeError(
                    "offline evaluation cannot pause for human approval"
                )
            if not isinstance(agent_result, LangGraphAgentRunResult):
                raise TypeError(
                    "unexpected Agent result: "
                    f"{type(agent_result).__name__}"
                )
            evaluation_started = time.perf_counter()
            evaluation = await evaluator.evaluate(
                case,
                agent_result.trace,
                agent_result.final_answer,
                trace_context=trace_context,
            )
            evaluation_duration_ms = (
                time.perf_counter() - evaluation_started
            ) * 1000
        except AgentRunFailedError as exc:
            cause = exc.__cause__
            if cause is not None and bool(getattr(cause, "retryable", False)):
                raise _retryable_task_error(cause) from exc
            raise
        except Exception as exc:
            if bool(getattr(exc, "retryable", False)):
                raise _retryable_task_error(exc) from exc
            raise

        self._result_repository.save(
            EvaluationCaseResult(
                run_id=run_id,
                dataset_version_id=dataset_version_id,
                case_key=case_key,
                task_id=task.id,
                agent_result=agent_result,
                evaluation=evaluation,
                performance=EvaluationCasePerformance(
                    agent_duration_ms=agent_duration_ms,
                    evaluation_duration_ms=evaluation_duration_ms,
                    total_duration_ms=(
                        time.perf_counter() - total_started
                    )
                    * 1000,
                ),
            )
        )
        # A failed evaluation is still a successfully completed business job.
        return HandlerSuccess(result=agent_result)


def _required_string(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or value == "":
        raise ValueError(f"task payload must contain non-empty string {name}")
    return value


def _required_uuid(payload: dict[str, Any], name: str) -> UUID:
    value = _required_string(payload, name)
    try:
        return UUID(value)
    except ValueError as exc:
        raise ValueError(f"task payload field {name} must be a UUID") from exc


def _retryable_task_error(exc: BaseException) -> RetryableTaskError:
    return RetryableTaskError(
        str(exc),
        retry_after_seconds=getattr(exc, "retry_after_seconds", None),
    )


__all__ = ["EvaluationAgent", "EvaluationCaseTaskHandler"]
