from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session, sessionmaker

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.thread_lock import ThreadExecutionLock
from app.observability.tracing import Tracer
from app.tasks.agent_handler import AgentTaskHandler
from app.tasks.execution import TaskCommandExecutor
from app.tasks.handler_registry import TaskHandlerRegistry
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.case_handler import EvaluationCaseTaskHandler
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.repository import (
    SqlAlchemyEvaluationCaseResultRepository,
    SqlAlchemyEvaluationDatasetRepository,
)
from app.evaluation.runtime import EvaluationRuntimeResolver


AgentFactory = Callable[[TaskService], LangGraphToolAgent]
CaseEvaluatorFactory = Callable[[], AgentCaseEvaluator]


def build_executor_factory(
    session_factory: sessionmaker[Session],
    agent_factory: AgentFactory,
    tracer: Tracer | None = None,
    case_evaluator_factory: CaseEvaluatorFactory | None = None,
    evaluation_runtime_resolver: EvaluationRuntimeResolver | None = None,
    thread_lock: ThreadExecutionLock | None = None,
) -> Callable[[], Iterator[TaskCommandExecutor]]:
    """Build a per-Celery-task dependency scope.

    The Agent factory is injected because model/tool configuration belongs to
    the application's composition root, not to the generic task framework.
    """

    @contextmanager
    def executor_factory() -> Iterator[TaskCommandExecutor]:
        with session_factory() as session:
            service = TaskService(SqlAlchemyTaskRepository(session))
            agent = agent_factory(service)
            agent_handler = AgentTaskHandler(agent, service, thread_lock=thread_lock)
            handlers = TaskHandlerRegistry(default_handler=agent_handler)
            if evaluation_runtime_resolver is not None:
                handlers.register(
                    "evaluation.case",
                    EvaluationCaseTaskHandler(
                        None,
                        EvaluationDatasetService(
                            SqlAlchemyEvaluationDatasetRepository(session_factory)
                        ),
                        None,
                        SqlAlchemyEvaluationCaseResultRepository(session_factory),
                        runtime_resolver=evaluation_runtime_resolver,
                    ),
                )
            elif case_evaluator_factory is not None:
                handlers.register(
                    "evaluation.case",
                    EvaluationCaseTaskHandler(
                        agent,
                        EvaluationDatasetService(
                            SqlAlchemyEvaluationDatasetRepository(session_factory)
                        ),
                        case_evaluator_factory(),
                        SqlAlchemyEvaluationCaseResultRepository(session_factory),
                    ),
                )
            yield TaskCommandExecutor(service, handlers, tracer=tracer)

    return executor_factory


__all__ = ["AgentFactory", "CaseEvaluatorFactory", "build_executor_factory"]
