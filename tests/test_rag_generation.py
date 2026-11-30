import asyncio

import pytest

from app.clients.llm_client import LLMMessage, StructuredLLMResponse
from app.rag.chunking import DocumentChunk
from app.rag.generation import (
    GroundedAnswerDraft,
    GroundedAnswerGenerator,
    GroundingError,
)
from app.rag.reranking import RerankedResult


def evidence(chunk_id: str, content: str, source: str) -> RerankedResult:
    return RerankedResult(
        chunk=DocumentChunk(
            chunk_id=chunk_id,
            document_id="runbook",
            position=0,
            content=content,
            start_character=10,
            end_character=10 + len(content),
            source=source,
        ),
        rerank_score=0.9,
        retrieval_score=0.03,
        original_rank=1,
        semantic_rank=1,
        keyword_rank=1,
    )


class FakeEvidenceRetriever:
    def __init__(self, results: list[RerankedResult]) -> None:
        self._results = results

    async def retrieve(
        self,
        query: str,
        top_k: int = 3,
        candidate_k: int = 10,
    ) -> list[RerankedResult]:
        return self._results[:top_k]


class FakeStructuredClient:
    def __init__(self, output: GroundedAnswerDraft) -> None:
        self._output = output
        self.messages: list[LLMMessage] | None = None

    async def complete_structured(
        self,
        messages: list[LLMMessage],
        response_model: type[GroundedAnswerDraft],
        max_output_tokens: int = 512,
    ) -> StructuredLLMResponse[GroundedAnswerDraft]:
        self.messages = messages
        assert response_model is GroundedAnswerDraft
        return StructuredLLMResponse(output=self._output)


def run_async(coro):
    return asyncio.run(coro)


def test_generator_builds_evidence_prompt_and_resolves_citations() -> None:
    client = FakeStructuredClient(
        GroundedAnswerDraft(
            answer="Reset the gateway connection pool [E1].",
            citation_ids=["E1"],
        )
    )
    generator = GroundedAnswerGenerator(
        retriever=FakeEvidenceRetriever(
            [
                evidence(
                    "gateway-reset",
                    "Reset the gateway connection pool.",
                    "runbooks/gateway.md",
                ),
                evidence(
                    "generic-network",
                    "Check general network health.",
                    "runbooks/network.md",
                ),
            ]
        ),
        llm_client=client,
    )

    result = run_async(generator.answer("How do I repair ERR_CONN_RESET?"))

    assert result.refused is False
    assert [citation.evidence_id for citation in result.citations] == ["E1"]
    assert result.citations[0].chunk_id == "gateway-reset"
    assert result.citations[0].source == "runbooks/gateway.md"
    assert client.messages is not None
    assert "<E1>" in client.messages[1].content
    assert "Reset the gateway connection pool." in client.messages[1].content


def test_generator_refuses_without_calling_model_when_no_evidence_exists() -> None:
    class FailingClient:
        async def complete_structured(self, *args, **kwargs):
            raise AssertionError("model must not be called")

    generator = GroundedAnswerGenerator(
        retriever=FakeEvidenceRetriever([]),
        llm_client=FailingClient(),
    )

    result = run_async(generator.answer("unknown question"))

    assert result.refused is True
    assert result.citations == []


def test_generator_rejects_a_citation_that_was_not_supplied() -> None:
    generator = GroundedAnswerGenerator(
        retriever=FakeEvidenceRetriever(
            [evidence("known", "Known evidence", "runbooks/known.md")]
        ),
        llm_client=FakeStructuredClient(
            GroundedAnswerDraft(
                answer="Unsupported answer [E99].",
                citation_ids=["E99"],
            )
        ),
    )

    with pytest.raises(GroundingError, match="E99"):
        run_async(generator.answer("question"))


def test_generator_accepts_model_refusal_for_insufficient_evidence() -> None:
    generator = GroundedAnswerGenerator(
        retriever=FakeEvidenceRetriever(
            [evidence("weak", "Only partial context", "runbooks/partial.md")]
        ),
        llm_client=FakeStructuredClient(
            GroundedAnswerDraft(
                answer="The supplied evidence is insufficient.",
                refused=True,
            )
        ),
    )

    result = run_async(generator.answer("question"))

    assert result.refused is True
    assert result.citations == []
