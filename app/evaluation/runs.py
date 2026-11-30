from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from app.evaluation.datasets import EvaluationDatasetVersion


class EvaluationRunStatus(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"
    CANCELLED = "CANCELLED"


class EvaluationRunNotFoundError(Exception):
    def __init__(self, run_id: UUID) -> None:
        self.run_id = run_id
        super().__init__(f"Evaluation run not found: {run_id}")


class EvaluationCaseRunStatus(StrEnum):
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"


class TokenPricingSnapshot(BaseModel):
    input_per_million_tokens: Decimal = Field(ge=Decimal("0"))
    output_per_million_tokens: Decimal = Field(ge=Decimal("0"))


class EvaluationRunConfig(BaseModel):
    model_version: str = Field(min_length=1, max_length=200)
    prompt_version: str = Field(min_length=1, max_length=200)
    agent_version: str = Field(min_length=1, max_length=200)
    judge_version: str = Field(min_length=1, max_length=200)
    pricing_currency: str | None = Field(default=None, min_length=3, max_length=3)
    agent_pricing_snapshot: TokenPricingSnapshot | None = None
    judge_pricing_snapshot: TokenPricingSnapshot | None = None

    @field_validator("pricing_currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value is not None else None

    @model_validator(mode="after")
    def validate_pricing_currency(self) -> "EvaluationRunConfig":
        has_pricing = (
            self.agent_pricing_snapshot is not None
            or self.judge_pricing_snapshot is not None
        )
        if has_pricing != (self.pricing_currency is not None):
            raise ValueError(
                "pricing_currency and at least one pricing snapshot "
                "must be configured together"
            )
        return self


class EvaluationRun(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    dataset_id: UUID
    dataset_version_id: UUID
    dataset_version_number: int = Field(ge=1)
    config: EvaluationRunConfig
    status: EvaluationRunStatus = EvaluationRunStatus.CREATED
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )
    started_at: datetime | None = None
    finished_at: datetime | None = None


class EvaluationCaseRun(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    position: int = Field(ge=0)
    case_key: str = Field(min_length=1, max_length=100)
    task_id: UUID | None = None
    status: EvaluationCaseRunStatus = EvaluationCaseRunStatus.PENDING


class EvaluationCaseDispatch(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    case_run_id: UUID
    run_id: UUID
    dataset_id: UUID
    dataset_version_id: UUID
    dataset_version_number: int = Field(ge=1)
    case_key: str = Field(min_length=1, max_length=100)
    attempts: int = Field(default=0, ge=0)
    available_at: datetime
    published_at: datetime | None = None
    failed_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class StartedEvaluationRun(BaseModel):
    run: EvaluationRun
    case_runs: list[EvaluationCaseRun]


class EvaluationCaseTaskSubmitter(Protocol):
    def submit(
        self,
        *,
        run_id: UUID,
        dataset_id: UUID,
        dataset_version_id: UUID,
        dataset_version_number: int,
        case_key: str,
    ) -> UUID: ...


class EvaluationRunRepository(Protocol):
    def create_run_plan(
        self,
        started: StartedEvaluationRun,
        dispatches: list[EvaluationCaseDispatch],
    ) -> None: ...

    def get_run(self, run_id: UUID) -> StartedEvaluationRun | None: ...

    def list_reconcilable_run_ids(self, limit: int = 100) -> list[UUID]: ...

    def list_pending_dispatches(self) -> list[EvaluationCaseDispatch]: ...

    def mark_dispatched(
        self,
        dispatch_id: UUID,
        case_run_id: UUID,
        task_id: UUID,
        published_at: datetime,
    ) -> None: ...

    def mark_dispatch_failed(
        self,
        dispatch_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
    ) -> None: ...

    def update_status_projection(
        self,
        run_id: UUID,
        case_statuses: dict[UUID, EvaluationCaseRunStatus],
        run_status: EvaluationRunStatus,
        finished_at: datetime | None,
    ) -> None: ...


class InMemoryEvaluationRunRepository:
    def __init__(self) -> None:
        self._runs: dict[UUID, StartedEvaluationRun] = {}
        self._dispatches: dict[UUID, EvaluationCaseDispatch] = {}

    def create_run_plan(
        self,
        started: StartedEvaluationRun,
        dispatches: list[EvaluationCaseDispatch],
    ) -> None:
        if started.run.id in self._runs:
            raise ValueError(f"evaluation run already exists: {started.run.id}")
        self._runs[started.run.id] = started.model_copy(deep=True)
        for dispatch in dispatches:
            self._dispatches[dispatch.id] = dispatch.model_copy(deep=True)

    def get_run(self, run_id: UUID) -> StartedEvaluationRun | None:
        started = self._runs.get(run_id)
        return None if started is None else started.model_copy(deep=True)

    def list_reconcilable_run_ids(self, limit: int = 100) -> list[UUID]:
        return [
            started.run.id
            for started in sorted(
                self._runs.values(),
                key=lambda item: item.run.created_at,
            )
            if started.run.status
            in {EvaluationRunStatus.QUEUED, EvaluationRunStatus.RUNNING}
        ][:limit]

    def list_pending_dispatches(self) -> list[EvaluationCaseDispatch]:
        return [
            dispatch.model_copy(deep=True)
            for dispatch in self._dispatches.values()
            if dispatch.published_at is None
            and dispatch.failed_at is None
            and dispatch.available_at <= datetime.now(UTC).replace(tzinfo=None)
        ]

    def mark_dispatched(
        self,
        dispatch_id: UUID,
        case_run_id: UUID,
        task_id: UUID,
        published_at: datetime,
    ) -> None:
        dispatch = self._dispatches[dispatch_id]
        self._dispatches[dispatch_id] = dispatch.model_copy(
            update={"published_at": published_at}
        )
        started = self._runs[dispatch.run_id]
        case_runs = [
            case_run.model_copy(
                update={
                    "task_id": task_id,
                    "status": EvaluationCaseRunStatus.QUEUED,
                }
            )
            if case_run.id == case_run_id
            else case_run
            for case_run in started.case_runs
        ]
        self._runs[dispatch.run_id] = StartedEvaluationRun(
            run=started.run.model_copy(
                update={"status": EvaluationRunStatus.RUNNING}
            ),
            case_runs=case_runs,
        )

    def mark_dispatch_failed(
        self,
        dispatch_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
    ) -> None:
        dispatch = self._dispatches[dispatch_id]
        self._dispatches[dispatch_id] = dispatch.model_copy(
            update={
                "attempts": attempts,
                "available_at": available_at,
                "last_error": last_error,
            }
        )

    def update_status_projection(
        self,
        run_id: UUID,
        case_statuses: dict[UUID, EvaluationCaseRunStatus],
        run_status: EvaluationRunStatus,
        finished_at: datetime | None,
    ) -> None:
        started = self._runs[run_id]
        self._runs[run_id] = StartedEvaluationRun(
            run=started.run.model_copy(
                update={"status": run_status, "finished_at": finished_at}
            ),
            case_runs=[
                case_run.model_copy(
                    update={"status": case_statuses[case_run.id]}
                )
                for case_run in started.case_runs
            ],
        )


class EvaluationRunService:
    def __init__(
        self,
        repository: EvaluationRunRepository,
    ) -> None:
        self._repository = repository

    def start(
        self,
        dataset_version: EvaluationDatasetVersion,
        config: EvaluationRunConfig,
    ) -> StartedEvaluationRun:
        now = datetime.now(UTC).replace(tzinfo=None)
        run = EvaluationRun(
            dataset_id=dataset_version.dataset_id,
            dataset_version_id=dataset_version.id,
            dataset_version_number=dataset_version.version_number,
            config=config,
            status=EvaluationRunStatus.QUEUED,
            started_at=now,
        )
        case_runs = [
            EvaluationCaseRun(
                run_id=run.id,
                position=position,
                case_key=case.case_id,
            )
            for position, case in enumerate(dataset_version.cases)
        ]
        started = StartedEvaluationRun(run=run, case_runs=case_runs)
        dispatches = [
            EvaluationCaseDispatch(
                case_run_id=case_run.id,
                run_id=run.id,
                dataset_id=dataset_version.dataset_id,
                dataset_version_id=dataset_version.id,
                dataset_version_number=dataset_version.version_number,
                case_key=case.case_id,
                available_at=now,
            )
            for case_run, case in zip(
                case_runs,
                dataset_version.cases,
                strict=True,
            )
        ]
        self._repository.create_run_plan(started, dispatches)
        return started


class EvaluationRunDispatcher:
    def __init__(
        self,
        repository: EvaluationRunRepository,
        task_submitter: EvaluationCaseTaskSubmitter,
    ) -> None:
        self._repository = repository
        self._task_submitter = task_submitter

    def dispatch_once(self) -> tuple[int, int]:
        published = 0
        failed = 0
        for dispatch in self._repository.list_pending_dispatches():
            try:
                task_id = self._task_submitter.submit(
                    run_id=dispatch.run_id,
                    dataset_id=dispatch.dataset_id,
                    dataset_version_id=dispatch.dataset_version_id,
                    dataset_version_number=dispatch.dataset_version_number,
                    case_key=dispatch.case_key,
                )
            except Exception as exc:
                failed += 1
                attempts = dispatch.attempts + 1
                self._repository.mark_dispatch_failed(
                    dispatch.id,
                    attempts,
                    datetime.now(UTC).replace(tzinfo=None),
                    str(exc),
                )
                continue
            self._repository.mark_dispatched(
                dispatch.id,
                dispatch.case_run_id,
                task_id,
                datetime.now(UTC).replace(tzinfo=None),
            )
            published += 1
        return published, failed


__all__ = [
    "EvaluationCaseRun",
    "EvaluationCaseRunStatus",
    "EvaluationCaseDispatch",
    "EvaluationCaseTaskSubmitter",
    "EvaluationRun",
    "EvaluationRunConfig",
    "TokenPricingSnapshot",
    "EvaluationRunRepository",
    "EvaluationRunNotFoundError",
    "EvaluationRunDispatcher",
    "EvaluationRunService",
    "EvaluationRunStatus",
    "InMemoryEvaluationRunRepository",
    "StartedEvaluationRun",
]
