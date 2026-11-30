from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from app.db.database import create_db_engine, create_session_factory
from app.runs.admission import (
    AgentRunCapacityExceededError,
    SqlAlchemyAgentRunAdmission,
)
from app.runs.models import AgentRunCreate
from app.runs.service import AgentRunService
from app.tasks.execution import TaskSubmissionService
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import TaskService
from tests.integration_config import POSTGRES_SKIP_REASON, TEST_POSTGRES_URL


@pytest.mark.skipif(
    TEST_POSTGRES_URL is None,
    reason=POSTGRES_SKIP_REASON,
)
def test_concurrent_admission_does_not_exceed_actor_capacity() -> None:
    assert TEST_POSTGRES_URL is not None
    engine = create_db_engine(TEST_POSTGRES_URL)
    session_factory = create_session_factory(engine)
    actor_id = f"capacity-{uuid4()}"
    barrier = Barrier(2)

    def submit(number: int) -> str:
        with session_factory() as session:
            task_service = TaskService(SqlAlchemyTaskRepository(session))
            run_service = AgentRunService(
                task_service,
                TaskSubmissionService(task_service),
                admission=SqlAlchemyAgentRunAdmission(
                    session,
                    max_active_runs_per_actor=1,
                ),
            )
            barrier.wait()
            try:
                run, _created = run_service.create(
                    AgentRunCreate(
                        question=f"concurrent run {number}",
                        idempotency_key=f"concurrent-{number}",
                    ),
                    actor_id=actor_id,
                )
                return str(run.id)
            except AgentRunCapacityExceededError:
                return "rejected"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, (1, 2)))
        assert results.count("rejected") == 1
        assert len([result for result in results if result != "rejected"]) == 1
    finally:
        engine.dispose()
