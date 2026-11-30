import pytest
from uuid import uuid4

from app.evaluation.datasets import (
    EvaluationDatasetService,
    EvaluationDatasetVersion,
    InMemoryEvaluationDatasetRepository,
)
from app.evaluation.models import AgentEvaluationCase


def case(case_id: str, root_cause: str) -> AgentEvaluationCase:
    return AgentEvaluationCase(
        case_id=case_id,
        question="Why is Kafka backlogged?",
        expected_root_cause=root_cause,
        reference_answer=root_cause,
    )


def test_new_expectations_create_v2_without_mutating_v1() -> None:
    repository = InMemoryEvaluationDatasetRepository()
    service = EvaluationDatasetService(repository)
    created = service.create_dataset(
        "Kafka diagnostics",
        [case("kafka-001", "Wrong v1 cause")],
    )

    version_two = service.create_version(
        created.dataset.id,
        [case("kafka-001", "Consumer throughput is too low")],
    )

    version_one = service.get_version(created.dataset.id, 1)
    assert version_one.version_number == 1
    assert version_one.cases[0].expected_root_cause == "Wrong v1 cause"
    assert version_two.version_number == 2
    assert version_two.cases[0].expected_root_cause == (
        "Consumer throughput is too low"
    )
    assert version_one.id != version_two.id


def test_repository_returns_deep_copies_of_version_snapshots() -> None:
    repository = InMemoryEvaluationDatasetRepository()
    service = EvaluationDatasetService(repository)
    created = service.create_dataset(
        "Kafka diagnostics",
        [case("kafka-001", "Original cause")],
    )

    returned = service.get_version(created.dataset.id, 1)
    returned.cases[0].expected_root_cause = "Mutated outside repository"

    stored = service.get_version(created.dataset.id, 1)
    assert stored.cases[0].expected_root_cause == "Original cause"


def test_dataset_version_rejects_duplicate_case_ids() -> None:
    with pytest.raises(ValueError, match="duplicate case IDs"):
        EvaluationDatasetVersion(
            dataset_id=uuid4(),
            version_number=1,
            cases=[case("same", "one"), case("same", "two")],
        )
