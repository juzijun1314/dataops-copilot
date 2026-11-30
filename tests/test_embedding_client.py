import asyncio
import json

import httpx
import pytest

from app.clients.embedding_client import (
    EmbeddingClientError,
    OpenAICompatibleEmbeddingProvider,
)
from app.rag.embeddings import EmbeddingResponseError


def test_provider_sorts_indexed_vectors_into_input_order() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/embeddings"
        assert json.loads(request.content) == {
            "model": "embedding-model",
            "input": ["first", "second", "third"],
        }
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 2, "embedding": [3, 0]},
                    {"index": 0, "embedding": [1, 0]},
                    {"index": 1, "embedding": [2, 0]},
                ]
            },
        )

    provider = OpenAICompatibleEmbeddingProvider(
        "https://embedding.example.test",
        "embedding-model",
        transport=httpx.MockTransport(handler),
    )

    vectors = asyncio.run(provider.embed(["first", "second", "third"]))

    assert vectors == [[1.0, 0.0], [2.0, 0.0], [3.0, 0.0]]


@pytest.mark.parametrize(
    "data",
    [
        [
            {"index": 0, "embedding": [1.0, 0.0]},
            {"index": 0, "embedding": [2.0, 0.0]},
        ],
        [{"index": 0, "embedding": [1.0, 0.0]}],
        [
            {"index": 0, "embedding": [1.0, 0.0]},
            {"index": 2, "embedding": [2.0, 0.0]},
        ],
    ],
)
def test_provider_rejects_indexes_that_do_not_match_inputs(data: list[dict]) -> None:
    provider = OpenAICompatibleEmbeddingProvider(
        "https://embedding.example.test",
        "embedding-model",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"data": data})
        ),
    )

    with pytest.raises(EmbeddingResponseError):
        asyncio.run(provider.embed(["first", "second"]))


def test_provider_preserves_retryable_http_metadata() -> None:
    provider = OpenAICompatibleEmbeddingProvider(
        "https://embedding.example.test",
        "embedding-model",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                429,
                headers={"Retry-After": "2.5"},
            )
        ),
    )

    with pytest.raises(EmbeddingClientError) as exc_info:
        asyncio.run(provider.embed(["first"]))

    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after_seconds == 2.5
    assert exc_info.value.retryable is True
