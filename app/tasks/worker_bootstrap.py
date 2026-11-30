from celery import Celery, Task
from sqlalchemy.orm import Session, sessionmaker

from app.tasks.composition import (
    AgentFactory,
    CaseEvaluatorFactory,
    build_executor_factory,
)
from app.observability.tracing import Tracer
from app.tasks.worker import AsyncRunner, register_execute_task
from app.evaluation.dispatch_task import register_evaluation_dispatch_task
from app.evaluation.reconcile_task import register_evaluation_reconcile_task
from app.evaluation.runtime import EvaluationRuntimeResolver
from app.tasks.outbox_task import register_task_outbox_dispatch_task
from app.agents.thread_lock import ThreadExecutionLock


def register_production_tasks(
    celery_app: Celery,
    session_factory: sessionmaker[Session],
    agent_factory: AgentFactory,
    tracer: Tracer | None = None,
    case_evaluator_factory: CaseEvaluatorFactory | None = None,
    evaluation_runtime_resolver: EvaluationRuntimeResolver | None = None,
    async_runner: AsyncRunner | None = None,
    thread_lock: ThreadExecutionLock | None = None,
) -> Task:
    """Register the execution task with explicitly injected production deps."""
    executor_factory = build_executor_factory(
        session_factory,
        agent_factory,
        tracer=tracer,
        case_evaluator_factory=case_evaluator_factory,
        evaluation_runtime_resolver=evaluation_runtime_resolver,
        thread_lock=thread_lock,
    )
    register_evaluation_dispatch_task(celery_app, session_factory)
    register_evaluation_reconcile_task(celery_app, session_factory)
    register_task_outbox_dispatch_task(celery_app, session_factory)
    if async_runner is None:
        return register_execute_task(celery_app, executor_factory)
    return register_execute_task(
        celery_app,
        executor_factory,
        async_runner=async_runner,
    )


__all__ = ["register_production_tasks"]
