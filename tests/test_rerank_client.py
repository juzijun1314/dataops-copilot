import asyncio
import json

import httpx
import pytest

from app.clients.rerank_client import (
    IndexedHttpRerankProvider,
    RerankClientError,
)
from app.rag.chunking import DocumentChunk
from app.rag.reranking import RerankResponseError, RerankScore


def chunk(chunk_id: str) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=chunk_id,
        document_id="runbook",
        position=0,
        content=f"content-{chunk_id}",
        start_character=0,
        end_character=len(f"content-{chunk_id}"),
        source=f"runbooks/{chunk_id}.md",
    )


def test_provider_maps_response_indexes_to_chunk_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rerank"
        assert json.loads(request.content) == {
            "model": "rerank-model",
            "query": "failure",
            "documents": ["content-A", "content-B", "content-C"],
            "top_n": 3,
        }
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 2, "relevance_score": 0.8},
                    {"index": 0, "relevance_score": 0.2},
                ]
            },
        )

    provider = IndexedHttpRerankProvider(
        "https://rerank.example.test",
        "rerank-model",
        transport=httpx.MockTransport(handler),
    )

    scores = asyncio.run(provider.rerank("failure", [chunk("A"), chunk("B"), chunk("C")]))

    assert scores == [
        RerankScore(chunk_id="B", score=0.9),
        RerankScore(chunk_id="C", score=0.8),
        RerankScore(chunk_id="A", score=0.2),
    ]


@pytest.mark.parametrize(
    "results",
    [
        [
            {"index": 0, "relevance_score": 0.9},
            {"index": 0, "relevance_score": 0.8},
        ],
        [{"index": 0, "relevance_score": 0.9}],
        [
            {"index": 0, "relevance_score": 0.9},
            {"index": 2, "relevance_score": 0.8},
        ],
    ],
)
def test_provider_rejects_indexes_that_do_not_cover_candidates(
    results: list[dict],
) -> None:
    provider = IndexedHttpRerankProvider(
        "https://rerank.example.test",
        "rerank-model",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"results": results})
        ),
    )

    with pytest.raises(RerankResponseError):
        asyncio.run(provider.rerank("failure", [chunk("A"), chunk("B")]))


def test_provider_preserves_retryable_http_metadata() -> None:
    provider = IndexedHttpRerankProvider(
        "https://rerank.example.test",
        "rerank-model",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                503,
                headers={"Retry-After": "4"},
            )
        ),
    )

    with pytest.raises(RerankClientError) as exc_info:
        asyncio.run(provider.rerank("failure", [chunk("A")]))

    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after_seconds == 4.0
    assert exc_info.value.retryable is True
