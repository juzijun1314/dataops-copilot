from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.orm_models import (
    ConversationMessageRecord,
    ConversationSessionRecord,
    TaskRecord,
    TaskResultRecord,
)
from app.sessions.models import (
    ConversationMessage,
    ConversationSession,
    ConversationTurn,
)


class ConversationSessionRepository(Protocol):
    def create(self, conversation: ConversationSession) -> None: ...

    def get(self, session_id: UUID) -> ConversationSession | None: ...

    def list_sessions(
        self,
        actor_id: str,
        limit: int,
        offset: int,
    ) -> list[ConversationSession]: ...

    def count_sessions(self, actor_id: str) -> int: ...

    def create_message(self, message: ConversationMessage) -> None: ...

    def touch_session(self, session_id: UUID, updated_at: datetime) -> None: ...

    def get_message_by_key(
        self,
        session_id: UUID,
        idempotency_key: str,
    ) -> ConversationMessage | None: ...

    def attach_message_run(self, message_id: UUID, run_id: UUID) -> bool: ...

    def list_messages(
        self,
        session_id: UUID,
        limit: int,
        offset: int,
    ) -> list[ConversationMessage]: ...

    def count_messages(self, session_id: UUID) -> int: ...

    def list_turns(
        self,
        session_id: UUID,
        limit: int,
        offset: int,
    ) -> list[ConversationTurn]: ...


class SqlAlchemyConversationSessionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, conversation: ConversationSession) -> None:
        with self._session.begin():
            self._session.add(
                ConversationSessionRecord(
                    id=conversation.id,
                    actor_id=conversation.actor_id,
                    title=conversation.title,
                    created_at=conversation.created_at,
                    updated_at=conversation.updated_at,
                )
            )

    def get(self, session_id: UUID) -> ConversationSession | None:
        row = self._session.get(ConversationSessionRecord, session_id)
        if row is None:
            return None
        return ConversationSession(
            id=row.id,
            actor_id=row.actor_id,
            title=row.title,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def list_sessions(
        self,
        actor_id: str,
        limit: int,
        offset: int,
    ) -> list[ConversationSession]:
        rows = self._session.scalars(
            select(ConversationSessionRecord)
            .where(ConversationSessionRecord.actor_id == actor_id)
            .order_by(
                ConversationSessionRecord.updated_at.desc(),
                ConversationSessionRecord.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [
            ConversationSession(
                id=row.id,
                actor_id=row.actor_id,
                title=row.title,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]

    def count_sessions(self, actor_id: str) -> int:
        return int(
            self._session.scalar(
                select(func.count())
                .select_from(ConversationSessionRecord)
                .where(ConversationSessionRecord.actor_id == actor_id)
            )
            or 0
        )

    def create_message(self, message: ConversationMessage) -> None:
        try:
            self._session.add(
                ConversationMessageRecord(
                    id=message.id,
                    session_id=message.session_id,
                    content=message.content,
                    idempotency_key=message.idempotency_key,
                    run_id=message.run_id,
                    created_at=message.created_at,
                )
            )
            self._session.commit()
        except IntegrityError:
            self._session.rollback()
            raise

    def touch_session(self, session_id: UUID, updated_at: datetime) -> None:
        self._session.execute(
            update(ConversationSessionRecord)
            .where(
                ConversationSessionRecord.id == session_id,
                ConversationSessionRecord.updated_at < updated_at,
            )
            .values(updated_at=updated_at)
        )
        self._session.commit()

    def get_message_by_key(
        self,
        session_id: UUID,
        idempotency_key: str,
    ) -> ConversationMessage | None:
        row = self._session.scalar(
            select(ConversationMessageRecord).where(
                ConversationMessageRecord.session_id == session_id,
                ConversationMessageRecord.idempotency_key == idempotency_key,
            )
        )
        return _to_message(row) if row is not None else None

    def attach_message_run(self, message_id: UUID, run_id: UUID) -> bool:
        result = self._session.execute(
            update(ConversationMessageRecord)
            .where(
                ConversationMessageRecord.id == message_id,
                ConversationMessageRecord.run_id.is_(None),
            )
            .values(run_id=run_id)
        )
        self._session.commit()
        return result.rowcount == 1

    def list_messages(
        self,
        session_id: UUID,
        limit: int,
        offset: int,
    ) -> list[ConversationMessage]:
        rows = self._session.scalars(
            select(ConversationMessageRecord)
            .where(ConversationMessageRecord.session_id == session_id)
            .order_by(
                ConversationMessageRecord.created_at,
                ConversationMessageRecord.id,
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [_to_message(row) for row in rows]

    def count_messages(self, session_id: UUID) -> int:
        return int(
            self._session.scalar(
                select(func.count())
                .select_from(ConversationMessageRecord)
                .where(ConversationMessageRecord.session_id == session_id)
            )
            or 0
        )

    def list_turns(
        self,
        session_id: UUID,
        limit: int,
        offset: int,
    ) -> list[ConversationTurn]:
        rows = self._session.execute(
            select(
                ConversationMessageRecord,
                TaskRecord,
                TaskResultRecord,
            )
            .outerjoin(
                TaskRecord,
                TaskRecord.id == ConversationMessageRecord.run_id,
            )
            .outerjoin(
                TaskResultRecord,
                TaskResultRecord.task_id == TaskRecord.id,
            )
            .where(ConversationMessageRecord.session_id == session_id)
            .order_by(
                ConversationMessageRecord.created_at,
                ConversationMessageRecord.id,
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [
            ConversationTurn(
                message_id=message.id,
                content=message.content,
                run_id=message.run_id,
                run_status=task.status if task is not None else None,
                trace_id=task.trace_id if task is not None else None,
                answer=result.final_answer if result is not None else None,
                total_tokens=result.total_tokens if result is not None else 0,
                approval_request=(
                    result.approval_request if result is not None else None
                ),
                created_at=message.created_at,
            )
            for message, task, result in rows
        ]


def _to_message(row: ConversationMessageRecord) -> ConversationMessage:
    return ConversationMessage(
        id=row.id,
        session_id=row.session_id,
        content=row.content,
        idempotency_key=row.idempotency_key,
        run_id=row.run_id,
        created_at=row.created_at,
    )


__all__ = [
    "ConversationSessionRepository",
    "SqlAlchemyConversationSessionRepository",
]

