from dataclasses import dataclass
from typing import Callable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.tools import ToolProvider
from app.clients.llm_client import LLMClient
from app.core.settings import Settings
from app.observability.tracing import Tracer


@dataclass(frozen=True)
class AgentRuntimeDependencies:
    """Already-created runtime clients shared by task executions."""

    llm_client: LLMClient
    tool_provider: ToolProvider
    max_steps: int = 5
    approval_required_tools: frozenset[str] = frozenset()
    checkpointer: BaseCheckpointSaver | None = None
    store: BaseStore | None = None
    tracer: Tracer | None = None


def make_agent_factory(
    dependencies: AgentRuntimeDependencies,
) -> Callable[[object], LangGraphToolAgent]:
    """Create the injection function expected by the task composition root."""

    def agent_factory(_task_service: object) -> LangGraphToolAgent:
        return LangGraphToolAgent(
            llm_client=dependencies.llm_client,
            tool_provider=dependencies.tool_provider,
            max_steps=dependencies.max_steps,
            approval_required_tools=set(dependencies.approval_required_tools),
            checkpointer=dependencies.checkpointer,
            store=dependencies.store,
            tracer=dependencies.tracer,
        )

    return agent_factory


def make_configured_agent_factory(
    settings: Settings,
    tool_provider: ToolProvider,
    *,
    max_steps: int = 5,
    approval_required_tools: frozenset[str] = frozenset(),
    tracer: Tracer | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
) -> Callable[[object], LangGraphToolAgent]:
    """Build an Agent factory from the loaded LLM configuration."""
    return make_agent_factory(
        AgentRuntimeDependencies(
            llm_client=LLMClient(
                base_url=settings.deepseek_base_url,
                model=settings.deepseek_model,
                api_key=settings.deepseek_api_key,
                tracer=tracer,
            ),
            tool_provider=tool_provider,
            max_steps=max_steps,
            approval_required_tools=approval_required_tools,
            tracer=tracer,
            checkpointer=checkpointer,
            store=store,
        )
    )


__all__ = [
    "AgentRuntimeDependencies",
    "make_agent_factory",
    "make_configured_agent_factory",
]
