import math
from typing import Protocol

from pydantic import BaseModel, Field

from app.rag.chunking import DocumentChunk


class EmbeddingResponseError(Exception):
    """The embedding provider returned a response the application cannot use."""


class EmbeddingProvider(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddedChunk(BaseModel):
    chunk: DocumentChunk
    embedding: list[float] = Field(min_length=1)


class ChunkEmbeddingService:
    def __init__(self, provider: EmbeddingProvider) -> None:
        self._provider = provider

    async def embed_chunks(
        self,
        chunks: list[DocumentChunk],
    ) -> list[EmbeddedChunk]:
        if not chunks:
            return []

        vectors = await self._provider.embed(
            [chunk.content for chunk in chunks]
        )
        self._validate_vectors(vectors, expected_count=len(chunks))
        return [
            EmbeddedChunk(chunk=chunk, embedding=vector)
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]

    async def embed_query(self, query: str) -> list[float]:
        if query == "":
            raise ValueError("query must not be empty")
        vectors = await self._provider.embed([query])
        self._validate_vectors(vectors, expected_count=1)
        return vectors[0]

    def _validate_vectors(
        self,
        vectors: list[list[float]],
        expected_count: int,
    ) -> None:
        if len(vectors) != expected_count:
            raise EmbeddingResponseError(
                "Embedding count does not match input text count"
            )

        dimensions = {len(vector) for vector in vectors}
        if dimensions == {0}:
            raise EmbeddingResponseError("Embedding vectors must not be empty")
        if len(dimensions) != 1:
            raise EmbeddingResponseError(
                "Embedding vectors have inconsistent dimensions"
            )
        if any(
            not math.isfinite(value)
            for vector in vectors
            for value in vector
        ):
            raise EmbeddingResponseError(
                "Embedding vectors contain non-finite values"
            )


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("Embedding dimensions must match")
    if not left:
        raise ValueError("Embedding vectors must not be empty")

    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        raise ValueError("Cosine similarity is undefined for a zero vector")

    dot_product = sum(
        left_value * right_value
        for left_value, right_value in zip(left, right, strict=True)
    )
    return dot_product / (left_norm * right_norm)
