from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.tasks.models import TaskCreate, TaskResult
from app.tasks.repository import InMemoryTaskRepository, SqlAlchemyTaskRepository
from app.tasks.service import TaskService


def make_result(task_id) -> TaskResult:
    now = datetime.now(UTC).replace(tzinfo=None)
    return TaskResult(
        task_id=task_id,
        thread_id="thread-1",
        final_answer="The answer is grounded.",
        steps=[{"tool": "get_task_status"}],
        trace=[{"kind": "FINAL_ANSWER"}],
        total_tokens=42,
        created_at=now,
        updated_at=now,
    )


def test_in_memory_repository_saves_and_reads_task_result() -> None:
    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="result-task")).task
    result = make_result(task.id)

    repository.save_result(result)

    assert repository.get_result(task.id) == result


def test_sqlalchemy_repository_saves_and_reads_task_result() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        repository = SqlAlchemyTaskRepository(session)
        task = TaskService(repository).create(TaskCreate(name="database-result")).task
        result = make_result(task.id)

        repository.save_result(result)

        assert repository.get_result(task.id) == result
    engine.dispose()


def test_result_update_preserves_created_at() -> None:
    repository = InMemoryTaskRepository()
    task = TaskService(repository).create(TaskCreate(name="result-update")).task
    first = make_result(task.id)
    repository.save_result(first)
    later = first.model_copy(
        update={
            "final_answer": "updated after resume",
            "created_at": first.created_at.replace(year=first.created_at.year + 1),
            "updated_at": first.updated_at.replace(year=first.updated_at.year + 1),
        }
    )

    repository.save_result(later)

    saved = repository.get_result(task.id)
    assert saved is not None
    assert saved.final_answer == "updated after resume"
    assert saved.created_at == first.created_at
    assert saved.updated_at == later.updated_at
