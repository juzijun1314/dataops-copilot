import asyncio
import json
from uuid import uuid4

import httpx
import pytest

from app.agents.langgraph_agent import LangGraphToolAgent
from app.agents.tools import ToolRegistry
from app.clients.llm_client import LLMClient
from app.observability.models import SpanStatus, TraceContext
from app.observability.tracing import InMemorySpanRepository, Tracer
from app.rag.chunking import DocumentChunk
from app.rag.embeddings import ChunkEmbeddingService, EmbeddedChunk
from app.rag.hybrid import HybridRetriever, KeywordSearchResult
from app.rag.reranking import RerankingRetriever, RerankScore
from app.rag.retrieval import SemanticRetriever, VectorSearchResult
from app.rag.tools import make_search_runbook_tool


class FakeEmbeddingProvider:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


class FakeKeywordStore:
    def __init__(self, chunk: DocumentChunk) -> None:
        self._chunk = chunk

    async def keyword_search(
        self,
        query: str,
        top_k: int,
    ) -> list[KeywordSearchResult]:
        return [KeywordSearchResult(chunk=self._chunk, score=0.9)]


class FakeRerankProvider:
    async def rerank(
        self,
        query: str,
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]:
        return [RerankScore(chunk_id=chunks[0].chunk_id, score=0.95)]


class FailingVectorStore:
    async def upsert(self, chunks: list[EmbeddedChunk]) -> None:
        return None

    async def search(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None = None,
    ) -> list:
        raise RuntimeError("database unavailable")


class FakeVectorStore:
    def __init__(self, chunk: DocumentChunk) -> None:
        self._chunk = chunk

    async def upsert(self, chunks: list[EmbeddedChunk]) -> None:
        raise AssertionError("retrieval must not write vectors")

    async def search(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None = None,
    ) -> list[VectorSearchResult]:
        return [VectorSearchResult(chunk=self._chunk, score=1.0)]


def test_rag_span_is_a_child_of_tool_execute() -> None:
    call_count = 0

    def model_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return httpx.Response(
                200,
                json={
                    "decision": {
                        "tool_call": {
                            "name": "search_runbook",
                            "arguments": {
                                "query": "Kafka backlog",
                                "top_k": 2,
                                "candidate_k": 5,
                            },
                        }
                    }
                },
            )

        request_body = json.loads(request.content)
        tool_message = next(
            message
            for message in request_body["messages"]
            if message["role"] == "tool"
        )
        assert "runbooks/kafka.md" in tool_message["content"]
        return httpx.Response(
            200,
            json={"decision": {"final_answer": "The consumer is too slow."}},
        )

    repository = InMemorySpanRepository()
    tracer = Tracer(repository)
    chunk = DocumentChunk(
        chunk_id="kafka-1",
        document_id="kafka-runbook",
        position=0,
        content="Check whether consumer throughput is below producer throughput.",
        start_character=0,
        end_character=64,
        source="runbooks/kafka.md",
    )
    vector_store = FakeVectorStore(chunk)
    semantic_retriever = SemanticRetriever(
        ChunkEmbeddingService(FakeEmbeddingProvider()),
        vector_store,
        tracer=tracer,
    )
    hybrid_retriever = HybridRetriever(
        semantic_retriever,
        FakeKeywordStore(chunk),
        tracer=tracer,
    )
    runbook_retriever = RerankingRetriever(
        hybrid_retriever,
        FakeRerankProvider(),
        tracer=tracer,
    )
    agent = LangGraphToolAgent(
        llm_client=LLMClient(
            base_url="https://llm.example.test",
            model="test-model",
            transport=httpx.MockTransport(model_handler),
            tracer=tracer,
        ),
        tool_registry=ToolRegistry(
            [make_search_runbook_tool(runbook_retriever, tracer)]
        ),
        tracer=tracer,
    )

    result = asyncio.run(
        agent.run(
            "Why is Kafka backlogged?",
            thread_id="rag-tool-run",
            trace_context=TraceContext(
                trace_id="rag-trace",
                attempt_id=uuid4(),
            ),
        )
    )

    assert result.final_answer == "The consumer is too slow."
    tool_span = next(
        span for span in repository.spans if span.name == "tool.execute"
    )
    rag_span = next(
        span for span in repository.spans if span.name == "rag.retrieve"
    )
    assert rag_span.parent_span_id == tool_span.span_id
    assert rag_span.attributes == {
        "rag.strategy": "hybrid_rerank",
        "rag.query_length": len("Kafka backlog"),
        "rag.top_k": 2,
        "rag.candidate_k": 5,
        "rag.result_count": 1,
        "rag.top_score": 0.95,
    }
    child_spans = {
        span.name: span
        for span in repository.spans
        if span.name
        in {"embedding.query", "vector.search", "keyword.search", "rerank"}
    }
    assert set(child_spans) == {
        "embedding.query",
        "vector.search",
        "keyword.search",
        "rerank",
    }
    assert all(
        span.parent_span_id == rag_span.span_id
        for span in child_spans.values()
    )


def test_completed_child_stays_successful_when_a_later_stage_fails() -> None:
    repository = InMemorySpanRepository()
    tracer = Tracer(repository)
    trace_context = TraceContext(
        trace_id="rag-failure-trace",
        attempt_id=uuid4(),
    )
    retriever = SemanticRetriever(
        ChunkEmbeddingService(FakeEmbeddingProvider()),
        FailingVectorStore(),
        tracer=tracer,
    )

    async def scenario() -> None:
        async with tracer.span("tool.execute", trace_context) as tool_scope:
            async with tracer.span(
                "rag.retrieve",
                tool_scope.context,
            ) as rag_scope:
                await retriever.retrieve(
                    "Kafka backlog",
                    trace_context=rag_scope.context,
                )

    with pytest.raises(RuntimeError, match="database unavailable"):
        asyncio.run(scenario())

    spans_by_name = {span.name: span for span in repository.spans}
    assert spans_by_name["embedding.query"].status is SpanStatus.SUCCESS
    assert spans_by_name["vector.search"].status is SpanStatus.ERROR
    assert spans_by_name["rag.retrieve"].status is SpanStatus.ERROR
    assert spans_by_name["tool.execute"].status is SpanStatus.ERROR
