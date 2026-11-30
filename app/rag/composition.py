from dataclasses import dataclass
from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from app.agents.tools import ToolProvider, ToolRegistry
from app.diagnostics.incidents import build_default_incident_catalog
from app.diagnostics.tools import make_diagnostic_tools
from app.observability.tracing import Tracer
from app.rag.embeddings import ChunkEmbeddingService, EmbeddingProvider
from app.rag.hybrid import HybridRetriever
from app.rag.pgvector_store import PgVectorStore
from app.rag.reranking import RerankingRetriever, RerankProvider
from app.rag.retrieval import SemanticRetriever
from app.rag.tools import make_search_runbook_tool


RagToolProviderFactory = Callable[
    [sessionmaker[Session], Tracer],
    ToolProvider,
]


@dataclass(frozen=True)
class RagToolDependencies:
    """External capabilities required to assemble the runbook RAG tool."""

    session_factory: sessionmaker[Session]
    embedding_provider: EmbeddingProvider
    rerank_provider: RerankProvider
    tracer: Tracer | None = None
    rrf_k: int = 60
    semantic_weight: float = 1.0
    keyword_weight: float = 1.0


def build_rag_tool_provider(
    dependencies: RagToolDependencies,
) -> ToolProvider:
    """Assemble the production RAG object graph behind ToolProvider."""

    vector_store = PgVectorStore(dependencies.session_factory)
    semantic_retriever = SemanticRetriever(
        ChunkEmbeddingService(dependencies.embedding_provider),
        vector_store,
        tracer=dependencies.tracer,
    )
    hybrid_retriever = HybridRetriever(
        semantic_retriever,
        vector_store,
        rrf_k=dependencies.rrf_k,
        semantic_weight=dependencies.semantic_weight,
        keyword_weight=dependencies.keyword_weight,
        tracer=dependencies.tracer,
    )
    reranking_retriever = RerankingRetriever(
        hybrid_retriever,
        dependencies.rerank_provider,
        tracer=dependencies.tracer,
    )
    return ToolRegistry(
        [
            *make_diagnostic_tools(build_default_incident_catalog()),
            make_search_runbook_tool(
                reranking_retriever,
                dependencies.tracer,
            )
        ]
    )


def make_rag_tool_provider_factory(
    embedding_provider: EmbeddingProvider,
    rerank_provider: RerankProvider,
    *,
    rrf_k: int = 60,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
) -> RagToolProviderFactory:
    """Bind supplier clients now and accept Worker-owned resources later."""

    def factory(
        session_factory: sessionmaker[Session],
        tracer: Tracer,
    ) -> ToolProvider:
        return build_rag_tool_provider(
            RagToolDependencies(
                session_factory=session_factory,
                embedding_provider=embedding_provider,
                rerank_provider=rerank_provider,
                tracer=tracer,
                rrf_k=rrf_k,
                semantic_weight=semantic_weight,
                keyword_weight=keyword_weight,
            )
        )

    return factory


__all__ = [
    "RagToolDependencies",
    "RagToolProviderFactory",
    "build_rag_tool_provider",
    "make_rag_tool_provider_factory",
]
