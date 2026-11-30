from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import Base
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.models import AgentEvaluationCase, ExpectedToolCall
from app.evaluation.repository import SqlAlchemyEvaluationDatasetRepository


def case(case_id: str, root_cause: str, tags: set[str]) -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id=case_id,
        question=f"Question for {case_id}",
        expected_tool_calls=[ExpectedToolCall(name="search_runbook")],
        expected_root_cause=root_cause,
        reference_answer=root_cause,
        tags=tags,
    )


def test_sql_repository_persists_version_cases_as_ordered_rows() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    repository = SqlAlchemyEvaluationDatasetRepository(
        create_session_factory(engine)
    )
    service = EvaluationDatasetService(repository)
    created = service.create_dataset(
        "DataOps diagnostics",
        [
            case("kafka-001", "Consumer throughput is low", {"kafka"}),
            case("postgres-001", "A lock blocks the query", {"postgres"}),
        ],
    )

    loaded = service.get_version(created.dataset.id, 1)

    assert [item.case_id for item in loaded.cases] == [
        "kafka-001",
        "postgres-001",
    ]
    assert loaded.cases[0].expected_tools == ["search_runbook"]
    assert loaded.cases[0].tags == {"kafka"}
    engine.dispose()


def test_sql_repository_appends_v2_without_changing_v1() -> None:
    engine = create_db_engine("sqlite://")
    Base.metadata.create_all(engine)
    repository = SqlAlchemyEvaluationDatasetRepository(
        create_session_factory(engine)
    )
    service = EvaluationDatasetService(repository)
    created = service.create_dataset(
        "DataOps diagnostics",
        [case("kafka-001", "Old cause", {"kafka"})],
    )

    service.create_version(
        created.dataset.id,
        [case("kafka-001", "Correct cause", {"kafka"})],
    )

    assert service.get_version(
        created.dataset.id, 1
    ).cases[0].expected_root_cause == "Old cause"
    assert service.get_version(
        created.dataset.id, 2
    ).cases[0].expected_root_cause == "Correct cause"
    engine.dispose()
