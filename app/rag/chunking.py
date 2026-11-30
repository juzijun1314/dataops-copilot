from typing import Any

from pydantic import BaseModel, Field


class KnowledgeDocument(BaseModel):
    document_id: str = Field(min_length=1, max_length=180)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1)
    source: str = Field(min_length=1, max_length=1000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentChunk(BaseModel):
    chunk_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    position: int = Field(ge=0)
    content: str = Field(min_length=1)
    start_character: int = Field(ge=0)
    end_character: int = Field(gt=0)
    source: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CharacterTextSplitter:
    """A deterministic baseline splitter using character windows."""

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50) -> None:
        if chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")
        if chunk_overlap < 0:
            raise ValueError("chunk_overlap must not be negative")
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def split(self, document: KnowledgeDocument) -> list[DocumentChunk]:
        chunks: list[DocumentChunk] = []
        start = 0
        position = 0

        while start < len(document.content):
            end = min(start + self._chunk_size, len(document.content))
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{document.document_id}:{position}",
                    document_id=document.document_id,
                    position=position,
                    content=document.content[start:end],
                    start_character=start,
                    end_character=end,
                    source=document.source,
                    metadata={
                        **document.metadata,
                        "document_title": document.title,
                    },
                )
            )

            if end == len(document.content):
                break
            start = end - self._chunk_overlap
            position += 1

        return chunks
