import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.agents.loop import AgentEventKind, AgentTraceEvent
from app.db.database import create_db_engine, create_session_factory
from app.db.orm_models import TaskRecord
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.datasets import EvaluationDatasetService
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import AgentQualityEvaluator, AgentQualityJudgment
from app.evaluation.repository import (
    SqlAlchemyEvaluationCaseResultRepository,
    SqlAlchemyEvaluationDatasetRepository,
    SqlAlchemyEvaluationRunRepository,
)
from app.evaluation.results import EvaluationCaseResult
from app.evaluation.runs import (
    EvaluationCaseRunStatus,
    EvaluationRunConfig,
    EvaluationRunService,
    EvaluationRunStatus,
)
from app.main import create_app
from app.tasks.models import TaskStatus


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ApiJudge:
    async def judge(self, *, candidate_answer: str, **kwargs):
        score = 1.0 if candidate_answer == "pass" else 0.0
        return AgentQualityJudgment(
            root_cause_correctness_score=score,
            answer_correctness_score=score,
            groundedness_score=score,
            diagnosed_root_cause="root cause",
            rationale="API fixture judgment",
        )


@pytest.fixture
def comparison_client(tmp_path: Path) -> Iterator[tuple[TestClient, str, str]]:
    database_url = f"sqlite:///{tmp_path / 'evaluation_api.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_db_engine(database_url)
    session_factory = create_session_factory(engine)
    cases = [
        AgentEvaluationCase(
            case_id=f"case-{index}",
            question=f"question {index}",
            maximum_tool_calls=0,
            expected_root_cause="root cause",
            reference_answer="pass",
        )
        for index in range(1, 3)
    ]
    created = EvaluationDatasetService(
        SqlAlchemyEvaluationDatasetRepository(session_factory)
    ).create_dataset("API evaluation", cases)
    run_repository = SqlAlchemyEvaluationRunRepository(session_factory)
    run_service = EvaluationRunService(run_repository)
    config_model = EvaluationRunConfig(
        model_version="model-a",
        prompt_version="prompt-v1",
        agent_version="agent-v1",
        judge_version="judge-v1",
    )
    baseline = run_service.start(created.initial_version, config_model)
    candidate = run_service.start(
        created.initial_version,
        config_model.model_copy(update={"model_version": "model-b"}),
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    for started in (baseline, candidate):
        run_repository.update_status_projection(
            started.run.id,
            {
                case_run.id: EvaluationCaseRunStatus.COMPLETED
                for case_run in started.case_runs
            },
            EvaluationRunStatus.COMPLETED,
            now,
        )
    result_repository = SqlAlchemyEvaluationCaseResultRepository(session_factory)

    def save_result(started, case, passed: bool) -> None:
        task_id = uuid4()
        with session_factory.begin() as session:
            session.add(
                TaskRecord(
                    id=task_id,
                    trace_id=uuid4().hex,
                    name="evaluation.case",
                    payload={},
                    idempotency_key=f"evaluation:{started.run.id}:{case.case_id}",
                    status=TaskStatus.SUCCESS,
                    version=4,
                    created_at=now,
                    updated_at=now,
                )
            )
        answer = "pass" if passed else "fail"
        agent_result = LangGraphAgentRunResult(
            thread_id=f"evaluation:{started.run.id}:{case.case_id}",
            final_answer=answer,
            steps=[],
            trace=[
                AgentTraceEvent(
                    sequence=1,
                    step=1,
                    kind=AgentEventKind.FINAL_ANSWER,
                    name="final_answer",
                    data={"answer": answer},
                )
            ],
            total_tokens=1,
        )
        evaluation = asyncio.run(
            AgentCaseEvaluator(AgentQualityEvaluator(ApiJudge())).evaluate(
                case, agent_result.trace, answer
            )
        )
        result_repository.save(
            EvaluationCaseResult(
                run_id=started.run.id,
                dataset_version_id=created.initial_version.id,
                case_key=case.case_id,
                task_id=task_id,
                agent_result=agent_result,
                evaluation=evaluation,
            )
        )

    save_result(baseline, cases[0], True)
    save_result(baseline, cases[1], True)
    save_result(candidate, cases[0], True)
    save_result(candidate, cases[1], False)
    engine.dispose()

    with TestClient(create_app(database_url=database_url)) as client:
        yield client, str(baseline.run.id), str(candidate.run.id)


def test_compare_api_returns_human_report_and_machine_release_gate(
    comparison_client,
) -> None:
    client, baseline_id, candidate_id = comparison_client

    detail = client.get(f"/evaluation-runs/{candidate_id}")
    assert detail.status_code == 200
    assert detail.json()["run"]["status"] == "COMPLETED"

    results_response = client.get(
        f"/evaluation-runs/{candidate_id}/results"
    )
    assert results_response.status_code == 200
    results_body = results_response.json()
    assert results_body["report"]["strict_pass_rate"] == 0.5
    assert [item["case_key"] for item in results_body["results"]] == [
        "case-1",
        "case-2",
    ]

    response = client.post(
        "/evaluation-runs/compare",
        json={
            "baseline_run_id": baseline_id,
            "candidate_run_id": candidate_id,
            "gate_policy": {
                "minimum_strict_pass_rate": 0.9,
                "minimum_execution_coverage": 1.0,
                "maximum_quality_regressions": 0,
                "allow_execution_errors": False,
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["comparison"]["quality_regressions"] == ["case-2"]
    assert body["comparison"]["candidate_report"]["strict_pass_rate"] == 0.5
    assert body["gate"]["release_gate_passed"] is False
    assert body["gate"]["policy"]["minimum_strict_pass_rate"] == 0.9
    assert [failure["code"] for failure in body["gate"]["failures"]] == [
        "STRICT_PASS_RATE_BELOW_MINIMUM",
        "TOO_MANY_QUALITY_REGRESSIONS",
    ]

    permissive = client.post(
        "/evaluation-runs/compare",
        json={
            "baseline_run_id": baseline_id,
            "candidate_run_id": candidate_id,
            "gate_policy": {
                "minimum_strict_pass_rate": 0.5,
                "minimum_execution_coverage": 1.0,
                "maximum_quality_regressions": 1,
                "allow_execution_errors": False,
            },
        },
    )
    assert permissive.status_code == 200
    assert permissive.json()["gate"]["release_gate_passed"] is True
    assert permissive.json()["gate"]["failures"] == []


def test_compare_api_requires_explicit_gate_policy(comparison_client) -> None:
    client, baseline_id, candidate_id = comparison_client

    response = client.post(
        "/evaluation-runs/compare",
        json={
            "baseline_run_id": baseline_id,
            "candidate_run_id": candidate_id,
        },
    )

    assert response.status_code == 422
