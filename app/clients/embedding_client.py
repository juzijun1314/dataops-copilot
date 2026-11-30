import math
from typing import Any

import httpx

from app.clients.http_client import ExternalJsonClient, ExternalServiceError
from app.rag.embeddings import EmbeddingResponseError


class EmbeddingClientError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
        retryable: bool = False,
    ) -> None:
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.retryable = retryable
        super().__init__(message)


class OpenAICompatibleEmbeddingProvider:
    """Adapt an indexed `/embeddings` response to EmbeddingProvider."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        api_key: str | None = None,
    ) -> None:
        if model == "":
            raise ValueError("model must not be empty")
        self._model = model
        self._json_client = ExternalJsonClient(
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
            headers=(
                {"Authorization": f"Bearer {api_key}"}
                if api_key
                else None
            ),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        try:
            payload = await self._json_client.post_json_object(
                "/embeddings",
                {"model": self._model, "input": texts},
            )
        except ExternalServiceError as exc:
            raise EmbeddingClientError(
                str(exc),
                status_code=exc.status_code,
                retry_after_seconds=exc.retry_after_seconds,
                retryable=exc.retryable,
            ) from exc

        return self._parse_vectors(payload, expected_count=len(texts))

    def _parse_vectors(
        self,
        payload: dict[str, Any],
        *,
        expected_count: int,
    ) -> list[list[float]]:
        data = payload.get("data")
        if not isinstance(data, list):
            raise EmbeddingResponseError(
                "Embedding response data must be a list"
            )

        vectors_by_index: dict[int, list[float]] = {}
        for item in data:
            if not isinstance(item, dict):
                raise EmbeddingResponseError(
                    "Embedding response item must be an object"
                )
            index = item.get("index")
            if isinstance(index, bool) or not isinstance(index, int):
                raise EmbeddingResponseError(
                    "Embedding response index must be an integer"
                )
            if index in vectors_by_index:
                raise EmbeddingResponseError(
                    "Embedding response contains duplicate indexes"
                )
            vectors_by_index[index] = self._parse_vector(item.get("embedding"))

        expected_indexes = set(range(expected_count))
        if set(vectors_by_index) != expected_indexes:
            raise EmbeddingResponseError(
                "Embedding response indexes do not match the input texts"
            )

        return [vectors_by_index[index] for index in range(expected_count)]

    @staticmethod
    def _parse_vector(raw_vector: Any) -> list[float]:
        if not isinstance(raw_vector, list) or not raw_vector:
            raise EmbeddingResponseError(
                "Embedding response vector must be a non-empty list"
            )
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in raw_vector
        ):
            raise EmbeddingResponseError(
                "Embedding response vector contains a non-numeric value"
            )
        vector = [float(value) for value in raw_vector]
        if any(not math.isfinite(value) for value in vector):
            raise EmbeddingResponseError(
                "Embedding response vector contains a non-finite value"
            )
        return vector


__all__ = ["EmbeddingClientError", "OpenAICompatibleEmbeddingProvider"]
