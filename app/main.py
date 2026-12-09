from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
import asyncio
import json
import logging
import time
from uuid import UUID
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy.orm import Session

from app.core.settings import Settings, get_settings
from app.db.database import create_db_engine, create_session_factory
from app.observability.models import TraceDetail, TraceTreeDetail
from app.observability.logging import bind_log_context, configure_logging
from app.observability.otel import build_configured_tracer_provider
from app.observability.repository import (
    SqlAlchemySpanRepository,
    TraceNotFoundError,
)
from app.observability.tree import build_trace_tree
from app.tasks.models import (
    ErrorDetail,
    Task,
    TaskCreate,
    TaskEvent,
    TaskPage,
    TaskStatus,
    TaskTransition,
    TaskApproval,
    TaskResult,
)
from app.tasks.repository import SqlAlchemyTaskRepository
from app.tasks.service import (
    InvalidTransitionError,
    TaskNotFoundError,
    TaskService,
    TaskVersionConflictError,
)
from app.tasks.execution import TaskSubmissionService
from app.evaluation.api_models import (
    CompareEvaluationRunsRequest,
    CompareEvaluationRunsResponse,
    CreateEvaluationDatasetRequest,
    CreateEvaluationRunRequest,
    EvaluationRunResultsResponse,
)
from app.evaluation.comparison import EvaluationRunComparisonService
from app.evaluation.gates import ReleaseGate
from app.evaluation.reporting import EvaluationRunReportService
from app.evaluation.repository import (
    SqlAlchemyEvaluationCaseResultRepository,
    SqlAlchemyEvaluationDatasetRepository,
    SqlAlchemyEvaluationRunRepository,
)
from app.evaluation.datasets import (
    CreatedEvaluationDataset,
    EvaluationDatasetService,
    EvaluationDatasetVersionNotFoundError,
)
from app.evaluation.runs import (
    EvaluationRunNotFoundError,
    EvaluationRunService,
    StartedEvaluationRun,
)
from app.security.authentication import (
    AccessTokenVerificationError,
    AccessTokenVerifier,
    AuthenticatedActor,
)
from app.runs.models import (
    AgentRun,
    AgentRunApproval,
    AgentRunCreate,
    AgentRunPage,
)
from app.runs.repository import SqlAlchemyAgentRunQueryRepository
from app.runs.admission import (
    AgentRunCapacityExceededError,
    SqlAlchemyAgentRunAdmission,
)
from app.runs.service import (
    AgentRunApprovalConflictError,
    AgentRunService,
)
from app.sessions.models import (
    ConversationMessagePage,
    ConversationSession,
    ConversationSessionCreate,
    ConversationSessionPage,
    ConversationTimelinePage,
    SessionMessageCreate,
)
from app.sessions.repository import SqlAlchemyConversationSessionRepository
from app.sessions.service import (
    ConversationMessageConflictError,
    ConversationSessionAccessDeniedError,
    ConversationSessionNotFoundError,
    ConversationSessionService,
)
from app.knowledge.models import (
    KnowledgeDocumentDetail,
    KnowledgeDocumentImport,
    KnowledgeDocumentPage,
    KnowledgeDocumentSummary,
)
from app.knowledge.service import (
    KnowledgeDocumentService,
    KnowledgeDocumentNotFoundError,
    KnowledgeEmbeddingNotConfiguredError,
)
from app.rag.embeddings import EmbeddingProvider


logger = logging.getLogger(__name__)


def create_app(
    database_url: str | None = None,
    settings: Settings | None = None,
    otel_tracer_provider: TracerProvider | None = None,
    token_verifier: AccessTokenVerifier | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    embedding_model_name: str = "unspecified",
) -> FastAPI:
    app_settings = settings or get_settings()
    if database_url is not None:
        app_settings = app_settings.model_copy(update={"database_url": database_url})
    configure_logging(app_settings.log_level)

    engine = create_db_engine(app_settings.database_url)
    session_factory = create_session_factory(engine)
    owns_tracer_provider = otel_tracer_provider is None
    tracer_provider = (
        otel_tracer_provider
        or build_configured_tracer_provider(
            app_settings.otel_service_name,
            app_settings.otel_exporter_otlp_traces_endpoint,
        )
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            if owns_tracer_provider:
                tracer_provider.shutdown()
            engine.dispose()

    app = FastAPI(title=app_settings.app_title, lifespan=lifespan)
    bearer_scheme = HTTPBearer(auto_error=False)
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=tracer_provider,
    )

    @app.middleware("http")
    async def add_request_context(request: Request, call_next):
        request_id = uuid4().hex
        started = time.perf_counter()
        with bind_log_context(request_id=request_id):
            logger.info(
                "HTTP request started",
                extra={
                    "event": "http.request_started",
                    "http.method": request.method,
                    "http.path": request.url.path,
                },
            )
            try:
                response = await call_next(request)
            except Exception:
                logger.exception(
                    "HTTP request failed",
                    extra={
                        "event": "http.request_failed",
                        "http.method": request.method,
                        "http.path": request.url.path,
                        "duration_ms": (time.perf_counter() - started) * 1000,
                    },
                )
                raise
            response.headers["X-Request-ID"] = request_id
            logger.info(
                "HTTP request completed",
                extra={
                    "event": "http.request_completed",
                    "http.method": request.method,
                    "http.path": request.url.path,
                    "http.status_code": response.status_code,
                    "duration_ms": (time.perf_counter() - started) * 1000,
                },
            )
            return response

    def get_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    def get_task_service(session: Session = Depends(get_session)) -> TaskService:
        return TaskService(SqlAlchemyTaskRepository(session))

    def get_span_repository() -> SqlAlchemySpanRepository:
        return SqlAlchemySpanRepository(session_factory)

    def get_submission_service(
        task_service: TaskService = Depends(get_task_service),
    ) -> TaskSubmissionService:
        return TaskSubmissionService(task_service)

    def get_agent_run_service(
        session: Session = Depends(get_session),
        task_service: TaskService = Depends(get_task_service),
        submission_service: TaskSubmissionService = Depends(
            get_submission_service
        ),
    ) -> AgentRunService:
        return AgentRunService(
            task_service,
            submission_service,
            admission=SqlAlchemyAgentRunAdmission(
                session,
                app_settings.max_active_agent_runs_per_actor,
            ),
        )

    def get_agent_run_query_repository(
        session: Session = Depends(get_session),
    ) -> SqlAlchemyAgentRunQueryRepository:
        return SqlAlchemyAgentRunQueryRepository(session)

    def get_conversation_session_service(
        session: Session = Depends(get_session),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> ConversationSessionService:
        return ConversationSessionService(
            SqlAlchemyConversationSessionRepository(session),
            run_service,
        )

    def get_knowledge_document_service() -> KnowledgeDocumentService:
        return KnowledgeDocumentService(
            session_factory,
            embedding_provider,
            embedding_model=embedding_model_name,
        )

    def get_authenticated_actor(
        credentials: HTTPAuthorizationCredentials | None = Depends(
            bearer_scheme
        ),
    ) -> AuthenticatedActor:
        if token_verifier is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="access token verifier is not configured",
            )
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="bearer access token is required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return token_verifier.verify(credentials.credentials)
        except AccessTokenVerificationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="bearer access token is invalid",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    def get_evaluation_comparison_service() -> EvaluationRunComparisonService:
        return EvaluationRunComparisonService(
            SqlAlchemyEvaluationRunRepository(session_factory),
            SqlAlchemyEvaluationCaseResultRepository(session_factory),
        )

    def get_evaluation_dataset_service() -> EvaluationDatasetService:
        return EvaluationDatasetService(
            SqlAlchemyEvaluationDatasetRepository(session_factory)
        )

    def get_evaluation_run_service() -> EvaluationRunService:
        return EvaluationRunService(
            SqlAlchemyEvaluationRunRepository(session_factory)
        )

    def get_evaluation_run_repository() -> SqlAlchemyEvaluationRunRepository:
        return SqlAlchemyEvaluationRunRepository(session_factory)

    def get_evaluation_result_repository(
    ) -> SqlAlchemyEvaluationCaseResultRepository:
        return SqlAlchemyEvaluationCaseResultRepository(session_factory)

    @app.exception_handler(TaskNotFoundError)
    async def handle_task_not_found(
        _request: Request,
        exc: TaskNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="TASK_NOT_FOUND", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.exception_handler(InvalidTransitionError)
    async def handle_invalid_transition(
        _request: Request,
        exc: InvalidTransitionError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="INVALID_TASK_TRANSITION", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=detail.model_dump(),
        )

    @app.exception_handler(TaskVersionConflictError)
    async def handle_task_version_conflict(
        _request: Request,
        exc: TaskVersionConflictError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="TASK_VERSION_CONFLICT", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=detail.model_dump(),
        )

    @app.exception_handler(AgentRunCapacityExceededError)
    async def handle_agent_run_capacity_exceeded(
        _request: Request,
        exc: AgentRunCapacityExceededError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="AGENT_RUN_CAPACITY_EXCEEDED", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=detail.model_dump(),
            headers={"Retry-After": "2"},
        )

    @app.exception_handler(TraceNotFoundError)
    async def handle_trace_not_found(
        _request: Request,
        exc: TraceNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="TRACE_NOT_FOUND", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.exception_handler(EvaluationDatasetVersionNotFoundError)
    async def handle_evaluation_dataset_version_not_found(
        _request: Request,
        exc: EvaluationDatasetVersionNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(
            code="EVALUATION_DATASET_VERSION_NOT_FOUND",
            message=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.exception_handler(EvaluationRunNotFoundError)
    async def handle_evaluation_run_not_found(
        _request: Request,
        exc: EvaluationRunNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(
            code="EVALUATION_RUN_NOT_FOUND",
            message=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.exception_handler(ConversationSessionNotFoundError)
    async def handle_conversation_session_not_found(
        _request: Request,
        exc: ConversationSessionNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="SESSION_NOT_FOUND", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.exception_handler(ConversationSessionAccessDeniedError)
    async def handle_conversation_session_access_denied(
        _request: Request,
        exc: ConversationSessionAccessDeniedError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="SESSION_ACCESS_DENIED", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=detail.model_dump(),
        )

    @app.exception_handler(ConversationMessageConflictError)
    async def handle_conversation_message_conflict(
        _request: Request,
        exc: ConversationMessageConflictError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="MESSAGE_CONFLICT", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=detail.model_dump(),
        )

    @app.exception_handler(AgentRunApprovalConflictError)
    async def handle_agent_run_approval_conflict(
        _request: Request,
        exc: AgentRunApprovalConflictError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="RUN_APPROVAL_CONFLICT", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=detail.model_dump(),
        )

    @app.exception_handler(KnowledgeEmbeddingNotConfiguredError)
    async def handle_knowledge_embedding_not_configured(
        _request: Request,
        exc: KnowledgeEmbeddingNotConfiguredError,
    ) -> JSONResponse:
        detail = ErrorDetail(
            code="EMBEDDING_PROVIDER_UNAVAILABLE",
            message=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=detail.model_dump(),
        )

    @app.exception_handler(KnowledgeDocumentNotFoundError)
    async def handle_knowledge_document_not_found(
        _request: Request,
        exc: KnowledgeDocumentNotFoundError,
    ) -> JSONResponse:
        detail = ErrorDetail(code="KNOWLEDGE_DOCUMENT_NOT_FOUND", message=str(exc))
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=detail.model_dump(),
        )

    @app.post("/tasks", response_model=Task)
    def create_task(
        command: TaskCreate,
        response: Response,
        task_service: TaskService = Depends(get_task_service),
    ) -> Task:
        result = task_service.create(command)
        if result.created:
            response.status_code = status.HTTP_201_CREATED
        return result.task

    def require_run_owner(
        run_id: UUID,
        actor: AuthenticatedActor,
        run_service: AgentRunService,
    ) -> None:
        task = run_service.get_task(run_id)
        if task.actor_id != actor.actor_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="actor cannot access this Agent Run",
            )

    @app.post("/runs", response_model=AgentRun)
    def create_agent_run(
        command: AgentRunCreate,
        response: Response,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> AgentRun:
        run, created = run_service.create(command, actor_id=actor.actor_id)
        if created:
            response.status_code = status.HTTP_201_CREATED
        return run

    @app.post(
        "/knowledge/documents",
        response_model=KnowledgeDocumentSummary,
    )
    async def import_knowledge_document(
        command: KnowledgeDocumentImport,
        response: Response,
        _actor: AuthenticatedActor = Depends(get_authenticated_actor),
        service: KnowledgeDocumentService = Depends(
            get_knowledge_document_service
        ),
    ) -> KnowledgeDocumentSummary:
        summary, created = await service.import_document(command)
        if created:
            response.status_code = status.HTTP_201_CREATED
        return summary

    @app.get(
        "/knowledge/documents",
        response_model=KnowledgeDocumentPage,
    )
    def list_knowledge_documents(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        _actor: AuthenticatedActor = Depends(get_authenticated_actor),
        service: KnowledgeDocumentService = Depends(
            get_knowledge_document_service
        ),
    ) -> KnowledgeDocumentPage:
        return service.list_documents(limit=limit, offset=offset)

    @app.get(
        "/knowledge/documents/{document_id}",
        response_model=KnowledgeDocumentDetail,
    )
    def get_knowledge_document(
        document_id: str = Path(min_length=1, max_length=180),
        _actor: AuthenticatedActor = Depends(get_authenticated_actor),
        service: KnowledgeDocumentService = Depends(
            get_knowledge_document_service
        ),
    ) -> KnowledgeDocumentDetail:
        return service.get_document(document_id)

    @app.delete(
        "/knowledge/documents/{document_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def delete_knowledge_document(
        document_id: str = Path(min_length=1, max_length=180),
        _actor: AuthenticatedActor = Depends(get_authenticated_actor),
        service: KnowledgeDocumentService = Depends(
            get_knowledge_document_service
        ),
    ) -> Response:
        await service.delete_document(document_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post(
        "/sessions",
        response_model=ConversationSession,
        status_code=status.HTTP_201_CREATED,
    )
    def create_conversation_session(
        command: ConversationSessionCreate,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> ConversationSession:
        return session_service.create(command, actor_id=actor.actor_id)

    @app.get("/sessions/{session_id}", response_model=ConversationSession)
    def get_conversation_session(
        session_id: UUID,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> ConversationSession:
        return session_service.get_for_actor(
            session_id,
            actor_id=actor.actor_id,
        )

    @app.get("/sessions", response_model=ConversationSessionPage)
    def list_conversation_sessions(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> ConversationSessionPage:
        return session_service.list_for_actor(
            actor_id=actor.actor_id,
            limit=limit,
            offset=offset,
        )

    @app.post("/sessions/{session_id}/messages", response_model=AgentRun)
    def send_session_message(
        session_id: UUID,
        command: SessionMessageCreate,
        response: Response,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> AgentRun:
        run, created = session_service.send_message(
            session_id,
            command,
            actor_id=actor.actor_id,
        )
        if created:
            response.status_code = status.HTTP_201_CREATED
        return run

    @app.get(
        "/sessions/{session_id}/messages",
        response_model=ConversationMessagePage,
    )
    def list_session_messages(
        session_id: UUID,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> ConversationMessagePage:
        return session_service.list_messages(
            session_id,
            actor_id=actor.actor_id,
            limit=limit,
            offset=offset,
        )

    @app.get(
        "/sessions/{session_id}/timeline",
        response_model=ConversationTimelinePage,
    )
    def get_session_timeline(
        session_id: UUID,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        session_service: ConversationSessionService = Depends(
            get_conversation_session_service
        ),
    ) -> ConversationTimelinePage:
        return session_service.get_timeline(
            session_id,
            actor_id=actor.actor_id,
            limit=limit,
            offset=offset,
        )

    @app.get("/runs/{run_id}", response_model=AgentRun)
    def get_agent_run(
        run_id: UUID,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> AgentRun:
        require_run_owner(run_id, actor, run_service)
        return run_service.get(run_id)

    @app.get("/runs/{run_id}/events")
    async def stream_agent_run_events(
        run_id: UUID,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> StreamingResponse:
        """Stream durable task state changes for a Run using SSE.

        The database remains the source of truth. Polling here keeps the
        endpoint safe across API replicas and avoids coupling the worker to a
        browser connection.
        """
        require_run_owner(run_id, actor, run_service)

        async def events() -> AsyncGenerator[str, None]:
            emitted = 0
            for _ in range(240):
                task = run_service.get_task(run_id)
                task_events = run_service.list_events(run_id)
                for event in task_events[emitted:]:
                    yield "data: " + json.dumps(
                        {
                            "type": "status",
                            "event": event.model_dump(mode="json"),
                        },
                        ensure_ascii=False,
                    ) + "\n\n"
                emitted = len(task_events)
                if task.status in {
                    TaskStatus.SUCCESS,
                    TaskStatus.FAILED,
                    TaskStatus.TIMEOUT,
                    TaskStatus.CANCELLED,
                }:
                    result = run_service._task_service.get_result(run_id)
                    yield "data: " + json.dumps(
                        {
                            "type": "completed",
                            "status": task.status.value,
                            "answer": (
                                result.final_answer if result is not None else None
                            ),
                        },
                        ensure_ascii=False,
                    ) + "\n\n"
                    return
                yield ": keep-alive\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/runs", response_model=AgentRunPage)
    def list_agent_runs(
        run_status: TaskStatus | None = Query(default=None, alias="status"),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        repository: SqlAlchemyAgentRunQueryRepository = Depends(
            get_agent_run_query_repository
        ),
    ) -> AgentRunPage:
        return repository.list_for_actor(
            actor.actor_id,
            status=run_status,
            limit=limit,
            offset=offset,
        )

    @app.post("/runs/{run_id}/cancel", response_model=AgentRun)
    def cancel_agent_run(
        run_id: UUID,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> AgentRun:
        require_run_owner(run_id, actor, run_service)
        return run_service.cancel(run_id)

    @app.post("/runs/{run_id}/approve", response_model=AgentRun)
    def approve_agent_run(
        run_id: UUID,
        command: AgentRunApproval,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        run_service: AgentRunService = Depends(get_agent_run_service),
    ) -> AgentRun:
        require_run_owner(run_id, actor, run_service)
        return run_service.approve(run_id, command)

    @app.post(
        "/evaluation-runs/compare",
        response_model=CompareEvaluationRunsResponse,
    )
    def compare_evaluation_runs(
        command: CompareEvaluationRunsRequest,
        comparison_service: EvaluationRunComparisonService = Depends(
            get_evaluation_comparison_service
        ),
    ) -> CompareEvaluationRunsResponse:
        try:
            comparison = comparison_service.compare(
                command.baseline_run_id,
                command.candidate_run_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        return CompareEvaluationRunsResponse(
            comparison=comparison,
            gate=ReleaseGate().evaluate(comparison, command.gate_policy),
        )

    @app.post(
        "/evaluation-datasets",
        response_model=CreatedEvaluationDataset,
        status_code=status.HTTP_201_CREATED,
    )
    def create_evaluation_dataset(
        command: CreateEvaluationDatasetRequest,
        dataset_service: EvaluationDatasetService = Depends(
            get_evaluation_dataset_service
        ),
    ) -> CreatedEvaluationDataset:
        return dataset_service.create_dataset(
            command.name,
            command.cases,
            command.description,
        )

    @app.post(
        "/evaluation-runs",
        response_model=StartedEvaluationRun,
        status_code=status.HTTP_201_CREATED,
    )
    def create_evaluation_run(
        command: CreateEvaluationRunRequest,
        dataset_service: EvaluationDatasetService = Depends(
            get_evaluation_dataset_service
        ),
        run_service: EvaluationRunService = Depends(get_evaluation_run_service),
    ) -> StartedEvaluationRun:
        version = dataset_service.get_version_by_id(command.dataset_version_id)
        return run_service.start(version, command.config)

    @app.get(
        "/evaluation-runs/{run_id}",
        response_model=StartedEvaluationRun,
    )
    def get_evaluation_run(
        run_id: UUID,
        run_repository: SqlAlchemyEvaluationRunRepository = Depends(
            get_evaluation_run_repository
        ),
    ) -> StartedEvaluationRun:
        started = run_repository.get_run(run_id)
        if started is None:
            raise EvaluationRunNotFoundError(run_id)
        return started

    @app.get(
        "/evaluation-runs/{run_id}/results",
        response_model=EvaluationRunResultsResponse,
    )
    def get_evaluation_run_results(
        run_id: UUID,
        run_repository: SqlAlchemyEvaluationRunRepository = Depends(
            get_evaluation_run_repository
        ),
        result_repository: SqlAlchemyEvaluationCaseResultRepository = Depends(
            get_evaluation_result_repository
        ),
    ) -> EvaluationRunResultsResponse:
        started = run_repository.get_run(run_id)
        if started is None:
            raise EvaluationRunNotFoundError(run_id)
        results_by_case = {
            result.case_key: result
            for result in result_repository.list_by_run(run_id)
        }
        ordered_results = [
            results_by_case[case_run.case_key]
            for case_run in started.case_runs
            if case_run.case_key in results_by_case
        ]
        return EvaluationRunResultsResponse(
            report=EvaluationRunReportService(
                run_repository,
                result_repository,
            ).get_report(run_id),
            results=ordered_results,
        )

    @app.post("/tasks/submit", response_model=Task)
    def submit_task(
        command: TaskCreate,
        response: Response,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        submission_service: TaskSubmissionService = Depends(
            get_submission_service
        ),
    ) -> Task:
        result = submission_service.submit(
            command,
            actor_id=actor.actor_id,
        )
        if result.created:
            response.status_code = status.HTTP_201_CREATED
        return result.task

    @app.get("/tasks", response_model=TaskPage)
    def list_tasks(
        status: TaskStatus | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        task_service: TaskService = Depends(get_task_service),
    ) -> TaskPage:
        return task_service.list(status, limit, offset)

    @app.get("/tasks/{task_id}", response_model=Task)
    def get_task(
        task_id: UUID,
        task_service: TaskService = Depends(get_task_service),
    ) -> Task:
        return task_service.get(task_id)

    @app.get("/tasks/{task_id}/events", response_model=list[TaskEvent])
    def list_task_events(
        task_id: UUID,
        task_service: TaskService = Depends(get_task_service),
    ) -> list[TaskEvent]:
        return task_service.list_events(task_id)

    @app.get("/tasks/{task_id}/result", response_model=TaskResult | None)
    def get_task_result(
        task_id: UUID,
        task_service: TaskService = Depends(get_task_service),
    ) -> TaskResult | None:
        task_service.get(task_id)
        return task_service.get_result(task_id)

    @app.post("/tasks/{task_id}/transitions", response_model=Task)
    def transition_task(
        task_id: UUID,
        command: TaskTransition,
        task_service: TaskService = Depends(get_task_service),
    ) -> Task:
        return task_service.transition(task_id, command)

    @app.post("/tasks/{task_id}/cancel", response_model=Task)
    def cancel_task(
        task_id: UUID,
        task_service: TaskService = Depends(get_task_service),
    ) -> Task:
        return task_service.cancel(task_id)

    @app.post("/tasks/{task_id}/approve", response_model=Task)
    def approve_task(
        task_id: UUID,
        command: TaskApproval,
        actor: AuthenticatedActor = Depends(get_authenticated_actor),
        task_service: TaskService = Depends(get_task_service),
    ) -> Task:
        task = task_service.get(task_id)
        if task.actor_id != actor.actor_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="actor cannot approve this task",
            )
        return task_service.approve(task_id, command)

    @app.get("/traces/{trace_id}", response_model=TraceDetail)
    def get_trace(
        trace_id: str = Path(min_length=1, max_length=64),
        repository: SqlAlchemySpanRepository = Depends(get_span_repository),
    ) -> TraceDetail:
        return TraceDetail(
            trace_id=trace_id,
            spans=repository.get_trace(trace_id),
        )

    @app.get("/traces/{trace_id}/tree", response_model=TraceTreeDetail)
    def get_trace_tree(
        trace_id: str = Path(min_length=1, max_length=64),
        repository: SqlAlchemySpanRepository = Depends(get_span_repository),
    ) -> TraceTreeDetail:
        spans = repository.get_trace(trace_id)
        return TraceTreeDetail(
            trace_id=trace_id,
            roots=build_trace_tree(spans),
        )

    return app


app: FastAPI = create_app()
