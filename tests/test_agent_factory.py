import httpx

from app.agents.factory import AgentRuntimeDependencies, make_agent_factory
from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.tools import ToolRegistry
from app.clients.llm_client import LLMClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore


def test_make_agent_factory_builds_langgraph_agent() -> None:
    llm = LLMClient(
        base_url="http://llm.test",
        model="test-model",
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
    )
    factory = make_agent_factory(
        AgentRuntimeDependencies(
            llm_client=llm,
            tool_provider=ToolRegistry([]),
            max_steps=3,
            approval_required_tools=frozenset({"delete_file"}),
            checkpointer=InMemorySaver(),
            store=InMemoryStore(),
        )
    )

    agent = factory(object())

    assert isinstance(agent, LangGraphToolAgent)
