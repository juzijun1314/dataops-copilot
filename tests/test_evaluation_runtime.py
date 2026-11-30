from uuid import uuid4

import pytest

from app.agents.tools import ToolRegistry
from app.clients.llm_client import LLMClient
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.datasets import EvaluationDatasetVersion
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.quality import AgentQualityEvaluator, AgentQualityJudgment
from app.evaluation.runtime import (
    AgentRuntimeProfile,
    EvaluationRuntimeVersionNotFoundError,
    VersionedEvaluationRuntimeFactory,
)
from app.evaluation.runs import (
    EvaluationRunConfig,
    EvaluationRunService,
    InMemoryEvaluationRunRepository,
)


class UnusedJudge:
    async def judge(self, **kwargs):
        return AgentQualityJudgment(
            root_cause_correctness_score=1.0,
            answer_correctness_score=1.0,
            groundedness_score=1.0,
            diagnosed_root_cause="root",
            rationale="unused",
        )


def start_run(repository, *, model_version="model-b"):
    version = EvaluationDatasetVersion(
        dataset_id=uuid4(),
        version_number=1,
        cases=[AgentEvaluationCase(case_id="case-1", question="question")],
    )
    return EvaluationRunService(repository).start(
        version,
        EvaluationRunConfig(
            model_version=model_version,
            prompt_version="prompt-v2",
            agent_version="agent-v2",
            judge_version="judge-v2",
        ),
    )


def test_runtime_factory_resolves_all_four_versions_from_run_config() -> None:
    repository = InMemoryEvaluationRunRepository()
    started = start_run(repository)
    model_client = LLMClient(base_url="https://model.invalid", model="model-b")
    evaluator = AgentCaseEvaluator(AgentQualityEvaluator(UnusedJudge()))
    factory = VersionedEvaluationRuntimeFactory(
        repository,
        model_clients={"model-b": model_client},
        prompts={"prompt-v2": "Version two system prompt."},
        agent_profiles={
            "agent-v2": AgentRuntimeProfile(
                max_steps=7,
                max_context_tokens=2048,
                max_output_tokens=256,
                allowed_tool_names={"search_runbook"},
            )
        },
        evaluators={"judge-v2": evaluator},
        tool_provider=ToolRegistry([]),
    )

    runtime = factory.resolve(started.run.id)

    assert runtime.agent._llm_client is model_client
    assert runtime.agent._system_prompt == "Version two system prompt."
    assert runtime.agent._max_steps == 7
    assert runtime.agent._max_output_tokens == 256
    assert runtime.agent._allowed_tool_names == frozenset({"search_runbook"})
    assert runtime.agent._intent_classifier is not None
    assert runtime.evaluator is evaluator


def test_runtime_factory_rejects_unregistered_version_without_fallback() -> None:
    repository = InMemoryEvaluationRunRepository()
    started = start_run(repository, model_version="unknown-model")
    factory = VersionedEvaluationRuntimeFactory(
        repository,
        model_clients={},
        prompts={"prompt-v2": "prompt"},
        agent_profiles={"agent-v2": AgentRuntimeProfile()},
        evaluators={
            "judge-v2": AgentCaseEvaluator(AgentQualityEvaluator(UnusedJudge()))
        },
        tool_provider=ToolRegistry([]),
    )

    with pytest.raises(
        EvaluationRuntimeVersionNotFoundError,
        match="Unknown evaluation model version: unknown-model",
    ):
        factory.resolve(started.run.id)
