from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import EvaluationCaseDispatchRecord, TaskRecord
from app.main import create_app


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def evaluation_api(tmp_path: Path) -> Iterator[tuple[TestClient, str]]:
    database_url = f"sqlite:///{tmp_path / 'evaluation_create.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    with TestClient(create_app(database_url=database_url)) as client:
        yield client, database_url


def dataset_payload() -> dict[str, object]:
    return {
        "name": "DataOps diagnostics",
        "description": "Golden cases for incident diagnosis",
        "cases": [
            {
                "case_id": "kafka-001",
                "question": "Why is Kafka backlogged?",
                "expected_intent": "diagnose_delay",
                "maximum_tool_calls": 1,
                "expected_tool_calls": [{"name": "search_runbook"}],
                "expected_root_cause": "Consumer throughput is too low.",
                "reference_answer": "Scale consumers.",
            },
            {
                "case_id": "spark-001",
                "question": "Why did the Spark job fail?",
                "maximum_tool_calls": 0,
                "expected_root_cause": "Executor memory was exhausted.",
                "reference_answer": "Increase executor memory.",
            },
        ],
    }


def test_create_dataset_then_create_durable_run_plan(evaluation_api) -> None:
    client, database_url = evaluation_api

    dataset_response = client.post(
        "/evaluation-datasets",
        json=dataset_payload(),
    )

    assert dataset_response.status_code == 201
    created = dataset_response.json()
    assert created["dataset"]["name"] == "DataOps diagnostics"
    assert created["initial_version"]["version_number"] == 1
    assert created["initial_version"]["dataset_id"] == created["dataset"]["id"]
    assert [case["case_id"] for case in created["initial_version"]["cases"]] == [
        "kafka-001",
        "spark-001",
    ]
    assert created["initial_version"]["cases"][0]["expected_intent"] == (
        "diagnose_delay"
    )

    run_response = client.post(
        "/evaluation-runs",
        json={
            "dataset_version_id": created["initial_version"]["id"],
            "config": {
                "model_version": "model-b",
                "prompt_version": "prompt-v2",
                "agent_version": "agent-v1",
                "judge_version": "judge-v1",
            },
        },
    )

    assert run_response.status_code == 201
    started = run_response.json()
    assert started["run"]["dataset_id"] == created["dataset"]["id"]
    assert started["run"]["dataset_version_id"] == created["initial_version"]["id"]
    assert started["run"]["dataset_version_number"] == 1
    assert started["run"]["status"] == "QUEUED"
    assert [item["case_key"] for item in started["case_runs"]] == [
        "kafka-001",
        "spark-001",
    ]
    assert all(item["status"] == "PENDING" for item in started["case_runs"])
    assert all(item["task_id"] is None for item in started["case_runs"])

    run_detail = client.get(f"/evaluation-runs/{started['run']['id']}")
    assert run_detail.status_code == 200
    assert run_detail.json() == started

    empty_results = client.get(
        f"/evaluation-runs/{started['run']['id']}/results"
    )
    assert empty_results.status_code == 200
    assert empty_results.json()["results"] == []
    assert empty_results.json()["report"]["evaluated_cases"] == 0
    assert empty_results.json()["report"]["active_cases"] == 2
    assert empty_results.json()["report"]["execution_coverage"] == 0.0
    assert empty_results.json()["report"]["pass_rate_on_evaluated"] is None

    engine = create_db_engine(database_url)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        dispatch_count = session.scalar(
            select(func.count()).select_from(EvaluationCaseDispatchRecord)
        )
        task_count = session.scalar(select(func.count()).select_from(TaskRecord))
    assert dispatch_count == 2
    assert task_count == 0
    engine.dispose()


def test_create_run_rejects_unknown_dataset_version(evaluation_api) -> None:
    client, _ = evaluation_api

    response = client.post(
        "/evaluation-runs",
        json={
            "dataset_version_id": str(uuid4()),
            "config": {
                "model_version": "model-b",
                "prompt_version": "prompt-v2",
                "agent_version": "agent-v1",
                "judge_version": "judge-v1",
            },
        },
    )

    assert response.status_code == 404
    assert response.json()["code"] == "EVALUATION_DATASET_VERSION_NOT_FOUND"

    unknown_run = client.get(f"/evaluation-runs/{uuid4()}")
    assert unknown_run.status_code == 404
    assert unknown_run.json()["code"] == "EVALUATION_RUN_NOT_FOUND"


def test_create_dataset_requires_at_least_one_case(evaluation_api) -> None:
    client, _ = evaluation_api

    response = client.post(
        "/evaluation-datasets",
        json={"name": "empty", "cases": []},
    )

    assert response.status_code == 422
