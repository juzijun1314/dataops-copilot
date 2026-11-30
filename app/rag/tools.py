from typing import Protocol

from pydantic import BaseModel, Field, model_validator

from app.agents.tools import RegisteredTool, ToolExecutionContext
from app.observability.models import TraceContext
from app.observability.tracing import Tracer
from app.rag.reranking import RerankedResult


class SearchRunbookArguments(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=20)
    candidate_k: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def validate_candidate_limit(self) -> "SearchRunbookArguments":
        if self.candidate_k < self.top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")
        return self


class RunbookRetriever(Protocol):
    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
        trace_context: TraceContext | None = None,
    ) -> list[RerankedResult]: ...


def make_search_runbook_tool(
    retriever: RunbookRetriever,
    tracer: Tracer | None = None,
) -> RegisteredTool:
    """Expose RAG evidence retrieval as a context-aware Agent tool."""

    async def search_runbook(
        raw_arguments: BaseModel,
        execution_context: ToolExecutionContext,
    ) -> dict[str, object]:
        arguments = SearchRunbookArguments.model_validate(raw_arguments)
        trace_context = execution_context.trace_context
        if tracer is None or trace_context is None:
            results = await retriever.retrieve(
                arguments.query,
                top_k=arguments.top_k,
                candidate_k=arguments.candidate_k,
            )
            return _evidence_output(results)

        async with tracer.span(
            "rag.retrieve",
            trace_context,
            {
                "rag.strategy": "hybrid_rerank",
                "rag.query_length": len(arguments.query),
                "rag.top_k": arguments.top_k,
                "rag.candidate_k": arguments.candidate_k,
            },
        ) as scope:
            results = await retriever.retrieve(
                arguments.query,
                top_k=arguments.top_k,
                candidate_k=arguments.candidate_k,
                trace_context=scope.context,
            )
            scope.set_attribute("rag.result_count", len(results))
            if results:
                scope.set_attribute("rag.top_score", results[0].rerank_score)
            return _evidence_output(results)

    return RegisteredTool(
        name="search_runbook",
        description=(
            "Search operational runbooks and return reranked evidence with sources"
        ),
        arguments_model=SearchRunbookArguments,
        contextual_handler=search_runbook,
        retry_safe=True,
    )


def _evidence_output(results: list[RerankedResult]) -> dict[str, object]:
    return {
        "evidence": [
            {
                "chunk_id": result.chunk.chunk_id,
                "source": result.chunk.source,
                "content": result.chunk.content,
                "retrieval_score": result.retrieval_score,
                "rerank_score": result.rerank_score,
            }
            for result in results
        ]
    }


__all__ = ["SearchRunbookArguments", "make_search_runbook_tool"]
