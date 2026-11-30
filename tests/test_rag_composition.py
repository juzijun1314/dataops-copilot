from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.observability.tracing import InMemorySpanRepository, Tracer
from app.rag.composition import (
    RagToolDependencies,
    build_rag_tool_provider,
    make_rag_tool_provider_factory,
)
from app.rag.chunking import DocumentChunk
from app.rag.reranking import RerankScore


class UnusedEmbeddingProvider:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise AssertionError("composition must not call providers eagerly")


class UnusedRerankProvider:
    async def rerank(
        self,
        query: str,
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]:
        raise AssertionError("composition must not call providers eagerly")


def test_rag_composition_exposes_search_runbook_without_eager_io() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    session_factory = sessionmaker(bind=engine, class_=Session)

    provider = build_rag_tool_provider(
        RagToolDependencies(
            session_factory=session_factory,
            embedding_provider=UnusedEmbeddingProvider(),
            rerank_provider=UnusedRerankProvider(),
        )
    )

    definitions = provider.definitions()

    assert [definition.name for definition in definitions] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_resource_metrics",
        "search_runbook",
    ]
    assert definitions[-1].input_schema["required"] == ["query"]

    engine.dispose()


def test_rag_factory_defers_worker_owned_dependencies() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    session_factory = sessionmaker(bind=engine, class_=Session)
    tracer = Tracer(InMemorySpanRepository())
    factory = make_rag_tool_provider_factory(
        UnusedEmbeddingProvider(),
        UnusedRerankProvider(),
    )

    provider = factory(session_factory, tracer)

    assert [item.name for item in provider.definitions()] == [
        "get_task_status",
        "get_dependencies",
        "query_task_logs",
        "query_resource_metrics",
        "search_runbook",
    ]
    engine.dispose()
