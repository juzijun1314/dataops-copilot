import math
from typing import Any

import httpx

from app.clients.http_client import ExternalJsonClient, ExternalServiceError
from app.rag.chunking import DocumentChunk
from app.rag.reranking import RerankResponseError, RerankScore


class RerankClientError(Exception):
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


class IndexedHttpRerankProvider:
    """Adapt an indexed `/rerank` response to chunk-based RerankScore values."""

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

    async def rerank(
        self,
        query: str,
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]:
        if not chunks:
            return []

        try:
            payload = await self._json_client.post_json_object(
                "/rerank",
                {
                    "model": self._model,
                    "query": query,
                    "documents": [chunk.content for chunk in chunks],
                    "top_n": len(chunks),
                },
            )
        except ExternalServiceError as exc:
            raise RerankClientError(
                str(exc),
                status_code=exc.status_code,
                retry_after_seconds=exc.retry_after_seconds,
                retryable=exc.retryable,
            ) from exc

        return self._parse_scores(payload, chunks)

    def _parse_scores(
        self,
        payload: dict[str, Any],
        chunks: list[DocumentChunk],
    ) -> list[RerankScore]:
        results = payload.get("results")
        if not isinstance(results, list):
            raise RerankResponseError("Rerank response results must be a list")

        scores: list[RerankScore] = []
        seen_indexes: set[int] = set()
        for item in results:
            if not isinstance(item, dict):
                raise RerankResponseError(
                    "Rerank response item must be an object"
                )
            index = item.get("index")
            if isinstance(index, bool) or not isinstance(index, int):
                raise RerankResponseError(
                    "Rerank response index must be an integer"
                )
            if index < 0 or index >= len(chunks):
                raise RerankResponseError(
                    "Rerank response index is outside the candidate range"
                )
            if index in seen_indexes:
                raise RerankResponseError(
                    "Rerank response contains duplicate indexes"
                )
            seen_indexes.add(index)

            raw_score = item.get("relevance_score")
            if (
                isinstance(raw_score, bool)
                or not isinstance(raw_score, (int, float))
            ):
                raise RerankResponseError(
                    "Rerank response score must be numeric"
                )
            score = float(raw_score)
            if not math.isfinite(score) or not 0.0 <= score <= 1.0:
                raise RerankResponseError(
                    "Rerank response score must be between 0 and 1"
                )
            scores.append(
                RerankScore(
                    chunk_id=chunks[index].chunk_id,
                    score=score,
                )
            )

        if seen_indexes != set(range(len(chunks))):
            raise RerankResponseError(
                "Rerank response indexes do not match the candidates"
            )
        return scores


__all__ = ["IndexedHttpRerankProvider", "RerankClientError"]
