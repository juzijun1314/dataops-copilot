import asyncio
import math

from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.db.orm_models import (
    EMBEDDING_DIMENSIONS,
    KnowledgeChunkRecord,
    KnowledgeDocumentRecord,
)
from app.rag.chunking import DocumentChunk
from app.rag.embeddings import EmbeddedChunk, cosine_similarity
from app.rag.hybrid import KeywordSearchResult
from app.rag.retrieval import VectorSearchResult, VectorStoreError


class PgVectorStore:
    """SQLAlchemy vector store with pgvector search and a SQLite test fallback."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    async def upsert(self, chunks: list[EmbeddedChunk]) -> None:
        if not chunks:
            return
        self._validate_embeddings(chunks)
        await asyncio.to_thread(self._upsert_sync, chunks)

    async def replace_document(
        self,
        document: KnowledgeDocumentRecord,
        chunks: list[EmbeddedChunk],
    ) -> None:
        document_id = document.document_id
        if document_id == "":
            raise ValueError("document_id must not be empty")
        if not chunks:
            raise ValueError("document replacement requires at least one chunk")
        if any(item.chunk.document_id != document_id for item in chunks):
            raise ValueError("all chunks must belong to the replaced document")
        self._validate_embeddings(chunks)
        await asyncio.to_thread(
            self._replace_document_sync,
            document,
            chunks,
        )

    async def update_document_metadata(
        self,
        document: KnowledgeDocumentRecord,
    ) -> None:
        await asyncio.to_thread(
            self._update_document_metadata_sync,
            document,
        )

    async def delete_document(self, document_id: str) -> None:
        if document_id == "":
            raise ValueError("document_id must not be empty")
        await asyncio.to_thread(self._delete_document_sync, document_id)

    async def search(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None = None,
    ) -> list[VectorSearchResult]:
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if minimum_score is not None and not -1 <= minimum_score <= 1:
            raise ValueError("minimum_score must be between -1 and 1")
        self._validate_vector(query_embedding, "Query embedding")
        return await asyncio.to_thread(
            self._search_sync,
            query_embedding,
            top_k,
            minimum_score,
        )

    async def keyword_search(
        self,
        query: str,
        top_k: int,
    ) -> list[KeywordSearchResult]:
        if query.strip() == "":
            raise ValueError("query must not be empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        return await asyncio.to_thread(self._keyword_search_sync, query, top_k)

    def _upsert_sync(self, chunks: list[EmbeddedChunk]) -> None:
        with self._session_factory() as session, session.begin():
            for item in chunks:
                chunk = item.chunk
                session.merge(
                    KnowledgeChunkRecord(
                        chunk_id=chunk.chunk_id,
                        document_id=chunk.document_id,
                        position=chunk.position,
                        content=chunk.content,
                        start_character=chunk.start_character,
                        end_character=chunk.end_character,
                        source=chunk.source,
                        chunk_metadata=chunk.metadata,
                        embedding=item.embedding,
                    )
                )

    def _replace_document_sync(
        self,
        document: KnowledgeDocumentRecord,
        chunks: list[EmbeddedChunk],
    ) -> None:
        document_id = document.document_id
        with self._session_factory() as session, session.begin():
            session.merge(document)
            session.execute(
                delete(KnowledgeChunkRecord).where(
                    KnowledgeChunkRecord.document_id == document_id
                )
            )
            for item in chunks:
                chunk = item.chunk
                session.add(
                    KnowledgeChunkRecord(
                        chunk_id=chunk.chunk_id,
                        document_id=chunk.document_id,
                        position=chunk.position,
                        content=chunk.content,
                        start_character=chunk.start_character,
                        end_character=chunk.end_character,
                        source=chunk.source,
                        chunk_metadata=chunk.metadata,
                        embedding=item.embedding,
                    )
                )

    def _update_document_metadata_sync(
        self,
        document: KnowledgeDocumentRecord,
    ) -> None:
        chunk_metadata = {
            **document.document_metadata,
            "document_title": document.title,
        }
        with self._session_factory() as session, session.begin():
            session.merge(document)
            session.execute(
                update(KnowledgeChunkRecord)
                .where(
                    KnowledgeChunkRecord.document_id == document.document_id
                )
                .values(
                    source=document.source,
                    chunk_metadata=chunk_metadata,
                )
            )

    def _delete_document_sync(self, document_id: str) -> None:
        with self._session_factory() as session, session.begin():
            session.execute(
                delete(KnowledgeChunkRecord).where(
                    KnowledgeChunkRecord.document_id == document_id
                )
            )
            session.execute(
                delete(KnowledgeDocumentRecord).where(
                    KnowledgeDocumentRecord.document_id == document_id
                )
            )

    def _search_sync(
        self,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None,
    ) -> list[VectorSearchResult]:
        with self._session_factory() as session:
            if session.get_bind().dialect.name == "postgresql":
                return self._search_postgres(
                    session,
                    query_embedding,
                    top_k,
                    minimum_score,
                )
            return self._search_in_python(
                session,
                query_embedding,
                top_k,
                minimum_score,
            )

    def _keyword_search_sync(
        self,
        query: str,
        top_k: int,
    ) -> list[KeywordSearchResult]:
        with self._session_factory() as session:
            if session.get_bind().dialect.name != "postgresql":
                raise VectorStoreError("Keyword search requires PostgreSQL")

            # pg_search's match-disjunction operator feeds the indexed text
            # query into ParadeDB.  pdb.score returns its BM25 relevance score.
            # OR-style candidate generation is intentional: the downstream RRF
            # and reranker need broad recall rather than an all-terms gate.
            matches = KnowledgeChunkRecord.content.op("|||")(query)
            rank = func.pdb.score(KnowledgeChunkRecord.chunk_id).label("score")
            statement = (
                select(KnowledgeChunkRecord, rank)
                .where(matches)
                .order_by(desc(rank), KnowledgeChunkRecord.chunk_id)
                .limit(top_k)
            )

            return [
                KeywordSearchResult(
                    chunk=self._to_document_chunk(record),
                    score=float(raw_score),
                )
                for record, raw_score in session.execute(statement)
            ]

    def _search_postgres(
        self,
        session: Session,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None,
    ) -> list[VectorSearchResult]:
        distance = KnowledgeChunkRecord.embedding.cosine_distance(
            query_embedding
        )
        score = (1 - distance).label("score")
        statement = select(KnowledgeChunkRecord, score)
        if minimum_score is not None:
            statement = statement.where(distance <= 1 - minimum_score)
        statement = statement.order_by(
            distance,
            KnowledgeChunkRecord.chunk_id,
        ).limit(top_k)

        return [
            self._to_search_result(record, float(raw_score))
            for record, raw_score in session.execute(statement)
        ]

    def _search_in_python(
        self,
        session: Session,
        query_embedding: list[float],
        top_k: int,
        minimum_score: float | None,
    ) -> list[VectorSearchResult]:
        records = session.scalars(select(KnowledgeChunkRecord)).all()
        results = [
            self._to_search_result(
                record,
                cosine_similarity(query_embedding, list(record.embedding)),
            )
            for record in records
        ]
        if minimum_score is not None:
            results = [item for item in results if item.score >= minimum_score]
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]

    def _to_search_result(
        self,
        record: KnowledgeChunkRecord,
        score: float,
    ) -> VectorSearchResult:
        return VectorSearchResult(
            chunk=self._to_document_chunk(record),
            score=max(-1.0, min(1.0, score)),
        )

    def _to_document_chunk(
        self,
        record: KnowledgeChunkRecord,
    ) -> DocumentChunk:
        return DocumentChunk(
            chunk_id=record.chunk_id,
            document_id=record.document_id,
            position=record.position,
            content=record.content,
            start_character=record.start_character,
            end_character=record.end_character,
            source=record.source,
            metadata=record.chunk_metadata,
        )

    def _validate_embeddings(self, chunks: list[EmbeddedChunk]) -> None:
        for item in chunks:
            self._validate_vector(item.embedding, "Stored embedding")

    def _validate_vector(self, vector: list[float], label: str) -> None:
        if len(vector) != EMBEDDING_DIMENSIONS:
            raise VectorStoreError(
                f"{label} must have {EMBEDDING_DIMENSIONS} dimensions"
            )
        if any(not math.isfinite(value) for value in vector):
            raise VectorStoreError(f"{label} contains non-finite values")
        if all(value == 0 for value in vector):
            raise VectorStoreError(f"{label} must not be a zero vector")
