from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class KnowledgeDocumentImport(BaseModel):
    document_id: str = Field(min_length=1, max_length=180)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=1_000_000)
    source: str = Field(min_length=1, max_length=1000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocumentSummary(BaseModel):
    document_id: str
    title: str
    source: str
    chunk_count: int = Field(ge=1)
    character_count: int = Field(ge=1)
    content_hash: str = Field(min_length=64, max_length=64)
    embedding_model: str = Field(min_length=1)
    chunk_size: int = Field(ge=1)
    chunk_overlap: int = Field(ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class KnowledgeDocumentDetail(KnowledgeDocumentSummary):
    content: str = Field(min_length=1)


class KnowledgeDocumentPage(BaseModel):
    items: list[KnowledgeDocumentSummary]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


__all__ = [
    "KnowledgeDocumentImport",
    "KnowledgeDocumentDetail",
    "KnowledgeDocumentPage",
    "KnowledgeDocumentSummary",
]
