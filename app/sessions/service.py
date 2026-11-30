from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.runs.models import AgentRun, AgentRunCreate
from app.runs.service import AgentRunService
from app.sessions.models import (
    ConversationMessage,
    ConversationMessagePage,
    ConversationSession,
    ConversationSessionCreate,
    ConversationSessionPage,
    ConversationTimelinePage,
    SessionMessageCreate,
)
from app.sessions.repository import ConversationSessionRepository


class ConversationSessionNotFoundError(Exception):
    def __init__(self, session_id: UUID) -> None:
        self.session_id = session_id
        super().__init__(f"Conversation Session {session_id} was not found")


class ConversationSessionAccessDeniedError(Exception):
    pass


class ConversationMessageConflictError(Exception):
    pass


class ConversationSessionService:
    def __init__(
        self,
        repository: ConversationSessionRepository,
        run_service: AgentRunService,
    ) -> None:
        self._repository = repository
        self._run_service = run_service

    def create(
        self,
        command: ConversationSessionCreate,
        *,
        actor_id: str,
    ) -> ConversationSession:
        now = datetime.now(UTC).replace(tzinfo=None)
        conversation = ConversationSession(
            id=uuid4(),
            actor_id=actor_id,
            title=command.title,
            created_at=now,
            updated_at=now,
        )
        self._repository.create(conversation)
        return conversation

    def get_for_actor(
        self,
        session_id: UUID,
        *,
        actor_id: str,
    ) -> ConversationSession:
        conversation = self._repository.get(session_id)
        if conversation is None:
            raise ConversationSessionNotFoundError(session_id)
        if conversation.actor_id != actor_id:
            raise ConversationSessionAccessDeniedError(
                "actor cannot access this Conversation Session"
            )
        return conversation

    def list_for_actor(
        self,
        *,
        actor_id: str,
        limit: int,
        offset: int,
    ) -> ConversationSessionPage:
        return ConversationSessionPage(
            items=self._repository.list_sessions(actor_id, limit, offset),
            total=self._repository.count_sessions(actor_id),
            limit=limit,
            offset=offset,
        )

    def send_message(
        self,
        session_id: UUID,
        command: SessionMessageCreate,
        *,
        actor_id: str,
    ) -> tuple[AgentRun, bool]:
        self.get_for_actor(session_id, actor_id=actor_id)
        message = self._repository.get_message_by_key(
            session_id,
            command.idempotency_key,
        )
        if message is not None and message.content != command.content:
            raise ConversationMessageConflictError(
                "message idempotency key was already used with other content"
            )
        if message is None:
            message_created_at = datetime.now(UTC).replace(tzinfo=None)
            message = ConversationMessage(
                id=uuid4(),
                session_id=session_id,
                content=command.content,
                idempotency_key=command.idempotency_key,
                created_at=message_created_at,
            )
            self._repository.create_message(message)
        self._repository.touch_session(session_id, message.created_at)

        run, created = self._run_service.create(
            AgentRunCreate(
                question=command.content,
                thread_id=str(session_id),
                idempotency_key=f"{session_id}:{command.idempotency_key}",
            ),
            actor_id=actor_id,
        )
        if message.run_id is None:
            attached = self._repository.attach_message_run(message.id, run.id)
            if not attached:
                latest = self._repository.get_message_by_key(
                    session_id,
                    command.idempotency_key,
                )
                if latest is None or latest.run_id != run.id:
                    raise ConversationMessageConflictError(
                        "message was attached to a different Agent Run"
                    )
        elif message.run_id != run.id:
            raise ConversationMessageConflictError(
                "message was attached to a different Agent Run"
            )
        return run, created

    def list_messages(
        self,
        session_id: UUID,
        *,
        actor_id: str,
        limit: int,
        offset: int,
    ) -> ConversationMessagePage:
        self.get_for_actor(session_id, actor_id=actor_id)
        return ConversationMessagePage(
            items=self._repository.list_messages(session_id, limit, offset),
            total=self._repository.count_messages(session_id),
            limit=limit,
            offset=offset,
        )

    def get_timeline(
        self,
        session_id: UUID,
        *,
        actor_id: str,
        limit: int,
        offset: int,
    ) -> ConversationTimelinePage:
        self.get_for_actor(session_id, actor_id=actor_id)
        return ConversationTimelinePage(
            items=self._repository.list_turns(session_id, limit, offset),
            total=self._repository.count_messages(session_id),
            limit=limit,
            offset=offset,
        )


__all__ = [
    "ConversationSessionAccessDeniedError",
    "ConversationMessageConflictError",
    "ConversationSessionNotFoundError",
    "ConversationSessionService",
]

