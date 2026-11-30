from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.orm_models import KnowledgeChunkRecord, KnowledgeDocumentRecord
from app.knowledge.models import (
    KnowledgeDocumentDetail,
    KnowledgeDocumentImport,
    KnowledgeDocumentPage,
    KnowledgeDocumentSummary,
)
from app.rag.chunking import CharacterTextSplitter, KnowledgeDocument
from app.rag.embeddings import ChunkEmbeddingService, EmbeddingProvider
from app.rag.pgvector_store import PgVectorStore


class KnowledgeDocumentService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedding_provider: EmbeddingProvider | None,
        *,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        embedding_model: str = "unspecified",
    ) -> None:
        self._session_factory = session_factory
        self._splitter = CharacterTextSplitter(chunk_size, chunk_overlap)
        self._embedding_service = (
            ChunkEmbeddingService(embedding_provider)
            if embedding_provider is not None
            else None
        )
        self._store = PgVectorStore(session_factory)
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._embedding_model = embedding_model

    async def import_document(
        self,
        command: KnowledgeDocumentImport,
    ) -> tuple[KnowledgeDocumentSummary, bool]:
        existing = self._get_record(command.document_id)
        content_hash = sha256(command.content.encode()).hexdigest()
        existing_chunk_count = (
            self._chunk_count(command.document_id)
            if existing is not None
            else 0
        )
        needs_reindex = (
            existing is None
            or existing_chunk_count == 0
            or existing.content_hash != content_hash
            or existing.embedding_model != self._embedding_model
            or existing.chunk_size != self._chunk_size
            or existing.chunk_overlap != self._chunk_overlap
        )
        if existing is not None and not needs_reindex:
            metadata_changed = (
                existing.title != command.title
                or existing.source != command.source
                or existing.document_metadata != command.metadata
            )
            if not metadata_changed:
                return (
                    self._to_summary(existing, existing_chunk_count),
                    False,
                )
            updated = KnowledgeDocumentRecord(
                document_id=existing.document_id,
                title=command.title,
                raw_content=existing.raw_content,
                source=command.source,
                content_hash=existing.content_hash,
                embedding_model=existing.embedding_model,
                chunk_size=existing.chunk_size,
                chunk_overlap=existing.chunk_overlap,
                document_metadata=command.metadata,
                created_at=existing.created_at,
                updated_at=datetime.now(UTC).replace(tzinfo=None),
            )
            await self._store.update_document_metadata(updated)
            return self._to_summary(updated, existing_chunk_count), False

        if self._embedding_service is None:
            raise KnowledgeEmbeddingNotConfiguredError(
                "embedding provider is not configured"
            )
        document = KnowledgeDocument(**command.model_dump())
        chunks = self._splitter.split(document)
        embedded = await self._embedding_service.embed_chunks(chunks)
        now = datetime.now(UTC).replace(tzinfo=None)
        record = KnowledgeDocumentRecord(
            document_id=command.document_id,
            title=command.title,
            raw_content=command.content,
            source=command.source,
            content_hash=content_hash,
            embedding_model=self._embedding_model,
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
            document_metadata=command.metadata,
            created_at=existing.created_at if existing is not None else now,
            updated_at=now,
        )
        await self._store.replace_document(record, embedded)
        return (
            self._to_summary(record, len(chunks)),
            existing is None,
        )

    def list_documents(
        self,
        *,
        limit: int,
        offset: int,
    ) -> KnowledgeDocumentPage:
        with self._session_factory() as session:
            chunk_counts = (
                select(
                    KnowledgeChunkRecord.document_id.label("document_id"),
                    func.count(KnowledgeChunkRecord.chunk_id).label(
                        "chunk_count"
                    ),
                )
                .group_by(KnowledgeChunkRecord.document_id)
                .subquery()
            )
            rows = session.execute(
                select(
                    KnowledgeDocumentRecord,
                    chunk_counts.c.chunk_count,
                    func.count().over().label("total_count"),
                )
                .join(
                    chunk_counts,
                    chunk_counts.c.document_id
                    == KnowledgeDocumentRecord.document_id,
                )
                .order_by(KnowledgeDocumentRecord.document_id)
                .limit(limit)
                .offset(offset)
            ).all()
            total = int(rows[0].total_count) if rows else self._count_documents(session)
        return KnowledgeDocumentPage(
            items=[
                self._to_summary(row, int(chunk_count))
                for row, chunk_count, _total_count in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_document(self, document_id: str) -> KnowledgeDocumentDetail:
        record = self._get_record(document_id)
        if record is None:
            raise KnowledgeDocumentNotFoundError(document_id)
        return KnowledgeDocumentDetail(
            **self._to_summary(
                record,
                self._chunk_count(document_id),
            ).model_dump(),
            content=record.raw_content,
        )

    async def delete_document(self, document_id: str) -> None:
        if self._get_record(document_id) is None:
            raise KnowledgeDocumentNotFoundError(document_id)
        await self._store.delete_document(document_id)

    def _get_record(
        self,
        document_id: str,
    ) -> KnowledgeDocumentRecord | None:
        with self._session_factory() as session:
            return session.get(KnowledgeDocumentRecord, document_id)

    def _chunk_count(self, document_id: str) -> int:
        with self._session_factory() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(KnowledgeChunkRecord)
                    .where(KnowledgeChunkRecord.document_id == document_id)
                )
                or 0
            )

    @staticmethod
    def _count_documents(session: Session) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(KnowledgeDocumentRecord)
            )
            or 0
        )

    @staticmethod
    def _to_summary(
        record: KnowledgeDocumentRecord,
        chunk_count: int,
    ) -> KnowledgeDocumentSummary:
        return KnowledgeDocumentSummary(
            document_id=record.document_id,
            title=record.title,
            source=record.source,
            chunk_count=chunk_count,
            character_count=len(record.raw_content),
            content_hash=record.content_hash,
            embedding_model=record.embedding_model,
            chunk_size=record.chunk_size,
            chunk_overlap=record.chunk_overlap,
            metadata=record.document_metadata,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class KnowledgeEmbeddingNotConfiguredError(Exception):
    pass


class KnowledgeDocumentNotFoundError(Exception):
    def __init__(self, document_id: str) -> None:
        super().__init__(f"Knowledge Document {document_id} was not found")


__all__ = [
    "KnowledgeDocumentService",
    "KnowledgeEmbeddingNotConfiguredError",
    "KnowledgeDocumentNotFoundError",
]
