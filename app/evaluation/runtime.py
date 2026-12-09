from dataclasses import dataclass
from typing import Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.intent import StructuredIntentClassifier
from app.agents.tools import ToolProvider
from app.clients.llm_client import LLMClient
from app.evaluation.case_evaluator import AgentCaseEvaluator
from app.evaluation.runs import EvaluationRunRepository
from app.observability.tracing import Tracer


RuntimeValue = TypeVar("RuntimeValue")


class EvaluationRuntimeVersionNotFoundError(Exception):
    def __init__(self, kind: str, version: str) -> None:
        self.kind = kind
        self.version = version
        super().__init__(f"Unknown evaluation {kind} version: {version}")


class AgentRuntimeProfile(BaseModel):
    max_steps: int = Field(default=5, ge=1)
    max_context_tokens: int = Field(default=4096, ge=2)
    max_output_tokens: int = Field(default=512, ge=1)
    max_tool_output_characters: int = Field(default=4000, ge=1)
    allowed_tool_names: set[str] | None = None


@dataclass(frozen=True)
class EvaluationRuntime:
    agent: LangGraphToolAgent
    evaluator: AgentCaseEvaluator


class EvaluationRuntimeResolver(Protocol):
    def resolve(self, run_id: UUID) -> EvaluationRuntime: ...


class VersionedEvaluationRuntimeFactory:
    """Resolve the immutable Run config into concrete execution dependencies."""

    def __init__(
        self,
        run_repository: EvaluationRunRepository,
        *,
        model_clients: dict[str, LLMClient],
        prompts: dict[str, str],
        agent_profiles: dict[str, AgentRuntimeProfile],
        evaluators: dict[str, AgentCaseEvaluator],
        tool_provider: ToolProvider,
        tracer: Tracer | None = None,
    ) -> None:
        self._run_repository = run_repository
        self._model_clients = dict(model_clients)
        self._prompts = dict(prompts)
        self._agent_profiles = dict(agent_profiles)
        self._evaluators = dict(evaluators)
        self._tool_provider = tool_provider
        self._tracer = tracer

    def resolve(self, run_id: UUID) -> EvaluationRuntime:
        started = self._run_repository.get_run(run_id)
        if started is None:
            raise ValueError(f"evaluation run was not found: {run_id}")
        config = started.run.config
        model_client = self._required(
            self._model_clients, "model", config.model_version
        )
        prompt = self._required(
            self._prompts, "prompt", config.prompt_version
        )
        profile = self._required(
            self._agent_profiles, "agent", config.agent_version
        )
        evaluator = self._required(
            self._evaluators, "judge", config.judge_version
        )
        if profile.max_output_tokens >= profile.max_context_tokens:
            raise ValueError(
                "agent profile max_output_tokens must be smaller than "
                "max_context_tokens"
            )
        return EvaluationRuntime(
            agent=LangGraphToolAgent(
                llm_client=model_client,
                tool_provider=self._tool_provider,
                max_steps=profile.max_steps,
                max_context_tokens=profile.max_context_tokens,
                max_output_tokens=profile.max_output_tokens,
                max_tool_output_characters=profile.max_tool_output_characters,
                allowed_tool_names=profile.allowed_tool_names,
                tracer=self._tracer,
                system_prompt=prompt,
                intent_classifier=StructuredIntentClassifier(model_client),
                enforce_evidence_gate=True,
            ),
            evaluator=evaluator,
        )

    @staticmethod
    def _required(
        catalog: dict[str, RuntimeValue],
        kind: str,
        version: str,
    ) -> RuntimeValue:
        value = catalog.get(version)
        if value is None:
            raise EvaluationRuntimeVersionNotFoundError(kind, version)
        return value


__all__ = [
    "AgentRuntimeProfile",
    "EvaluationRuntime",
    "EvaluationRuntimeResolver",
    "EvaluationRuntimeVersionNotFoundError",
    "VersionedEvaluationRuntimeFactory",
]
