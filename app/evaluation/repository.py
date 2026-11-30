from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.orm_models import (
    EvaluationCaseRecord,
    EvaluationCaseResultRecord,
    EvaluationCaseDispatchRecord,
    EvaluationCaseRunRecord,
    EvaluationDatasetRecord,
    EvaluationDatasetVersionRecord,
    EvaluationRunRecord,
)
from app.evaluation.datasets import (
    EvaluationDataset,
    EvaluationDatasetVersion,
)
from app.evaluation.models import AgentEvaluationCase
from app.evaluation.case_evaluator import AgentCaseEvaluation
from app.evaluation.results import EvaluationCasePerformance, EvaluationCaseResult
from app.agents.langgraph_agent import LangGraphAgentRunResult
from app.evaluation.runs import (
    EvaluationCaseDispatch,
    EvaluationCaseRun,
    EvaluationCaseRunStatus,
    EvaluationRun,
    EvaluationRunConfig,
    EvaluationRunStatus,
    StartedEvaluationRun,
)


class SqlAlchemyEvaluationDatasetRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_dataset_with_version(
        self,
        dataset: EvaluationDataset,
        version: EvaluationDatasetVersion,
    ) -> None:
        with self._session_factory.begin() as session:
            session.add(
                EvaluationDatasetRecord(
                    id=dataset.id,
                    name=dataset.name,
                    description=dataset.description,
                    created_at=dataset.created_at,
                )
            )
            session.flush()
            self._add_version(session, version)

    def get_dataset(self, dataset_id: UUID) -> EvaluationDataset | None:
        with self._session_factory() as session:
            record = session.get(EvaluationDatasetRecord, dataset_id)
            if record is None:
                return None
            return EvaluationDataset(
                id=record.id,
                name=record.name,
                description=record.description,
                created_at=record.created_at,
            )

    def add_version(self, version: EvaluationDatasetVersion) -> None:
        with self._session_factory.begin() as session:
            self._add_version(session, version)

    def get_version(
        self,
        dataset_id: UUID,
        version_number: int,
    ) -> EvaluationDatasetVersion | None:
        with self._session_factory() as session:
            record = session.scalar(
                select(EvaluationDatasetVersionRecord).where(
                    EvaluationDatasetVersionRecord.dataset_id == dataset_id,
                    EvaluationDatasetVersionRecord.version_number
                    == version_number,
                )
            )
            if record is None:
                return None
            return self._to_version(session, record)

    def get_latest_version(
        self,
        dataset_id: UUID,
    ) -> EvaluationDatasetVersion | None:
        with self._session_factory() as session:
            record = session.scalar(
                select(EvaluationDatasetVersionRecord)
                .where(EvaluationDatasetVersionRecord.dataset_id == dataset_id)
                .order_by(desc(EvaluationDatasetVersionRecord.version_number))
                .limit(1)
            )
            if record is None:
                return None
            return self._to_version(session, record)

    def get_version_by_id(
        self,
        version_id: UUID,
    ) -> EvaluationDatasetVersion | None:
        with self._session_factory() as session:
            record = session.get(EvaluationDatasetVersionRecord, version_id)
            if record is None:
                return None
            return self._to_version(session, record)

    def get_case(
        self,
        dataset_version_id: UUID,
        case_key: str,
    ) -> AgentEvaluationCase | None:
        with self._session_factory() as session:
            record = session.scalar(
                select(EvaluationCaseRecord).where(
                    EvaluationCaseRecord.version_id == dataset_version_id,
                    EvaluationCaseRecord.case_key == case_key,
                )
            )
            if record is None:
                return None
            return AgentEvaluationCase.model_validate(record.definition)

    def _add_version(
        self,
        session: Session,
        version: EvaluationDatasetVersion,
    ) -> None:
        session.add(
            EvaluationDatasetVersionRecord(
                id=version.id,
                dataset_id=version.dataset_id,
                version_number=version.version_number,
                created_at=version.created_at,
            )
        )
        session.flush()
        session.add_all(
            [
                EvaluationCaseRecord(
                    id=uuid4(),
                    version_id=version.id,
                    position=position,
                    case_key=case.case_id,
                    question=case.question,
                    tags=sorted(case.tags),
                    definition=case.model_dump(mode="json"),
                )
                for position, case in enumerate(version.cases)
            ]
        )

    def _to_version(
        self,
        session: Session,
        record: EvaluationDatasetVersionRecord,
    ) -> EvaluationDatasetVersion:
        case_records = session.scalars(
            select(EvaluationCaseRecord)
            .where(EvaluationCaseRecord.version_id == record.id)
            .order_by(EvaluationCaseRecord.position)
        ).all()
        return EvaluationDatasetVersion(
            id=record.id,
            dataset_id=record.dataset_id,
            version_number=record.version_number,
            cases=[
                AgentEvaluationCase.model_validate(case_record.definition)
                for case_record in case_records
            ],
            created_at=record.created_at,
        )


class SqlAlchemyEvaluationRunRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_run_plan(
        self,
        started: StartedEvaluationRun,
        dispatches: list[EvaluationCaseDispatch],
    ) -> None:
        with self._session_factory.begin() as session:
            run = started.run
            session.add(
                EvaluationRunRecord(
                    id=run.id,
                    dataset_id=run.dataset_id,
                    dataset_version_id=run.dataset_version_id,
                    dataset_version_number=run.dataset_version_number,
                    config=run.config.model_dump(mode="json"),
                    status=run.status,
                    created_at=run.created_at,
                    started_at=run.started_at,
                    finished_at=run.finished_at,
                )
            )
            session.flush()
            session.add_all(
                [
                    EvaluationCaseRunRecord(
                        id=case_run.id,
                        run_id=case_run.run_id,
                        position=case_run.position,
                        case_key=case_run.case_key,
                        task_id=case_run.task_id,
                        status=case_run.status,
                    )
                    for case_run in started.case_runs
                ]
            )
            session.flush()
            session.add_all(
                [
                    EvaluationCaseDispatchRecord(
                        id=dispatch.id,
                        case_run_id=dispatch.case_run_id,
                        run_id=dispatch.run_id,
                        dataset_id=dispatch.dataset_id,
                        dataset_version_id=dispatch.dataset_version_id,
                        dataset_version_number=dispatch.dataset_version_number,
                        case_key=dispatch.case_key,
                        attempts=dispatch.attempts,
                        available_at=dispatch.available_at,
                        published_at=dispatch.published_at,
                        failed_at=dispatch.failed_at,
                        last_error=dispatch.last_error,
                        created_at=dispatch.created_at,
                    )
                    for dispatch in dispatches
                ]
            )

    def get_run(self, run_id: UUID) -> StartedEvaluationRun | None:
        with self._session_factory() as session:
            record = session.get(EvaluationRunRecord, run_id)
            if record is None:
                return None
            case_records = session.scalars(
                select(EvaluationCaseRunRecord)
                .where(EvaluationCaseRunRecord.run_id == run_id)
                .order_by(EvaluationCaseRunRecord.position)
            ).all()
            return StartedEvaluationRun(
                run=self._to_run(record),
                case_runs=[self._to_case_run(item) for item in case_records],
            )

    def list_reconcilable_run_ids(self, limit: int = 100) -> list[UUID]:
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(EvaluationRunRecord.id)
                    .where(
                        EvaluationRunRecord.status.in_(
                            [
                                EvaluationRunStatus.QUEUED,
                                EvaluationRunStatus.RUNNING,
                            ]
                        )
                    )
                    .order_by(EvaluationRunRecord.created_at)
                    .limit(limit)
                ).all()
            )

    def list_pending_dispatches(self) -> list[EvaluationCaseDispatch]:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self._session_factory() as session:
            records = session.scalars(
                select(EvaluationCaseDispatchRecord)
                .where(
                    EvaluationCaseDispatchRecord.published_at.is_(None),
                    EvaluationCaseDispatchRecord.failed_at.is_(None),
                    EvaluationCaseDispatchRecord.available_at <= now,
                )
                .order_by(EvaluationCaseDispatchRecord.created_at)
            ).all()
            return [self._to_dispatch(item) for item in records]

    def mark_dispatched(
        self,
        dispatch_id: UUID,
        case_run_id: UUID,
        task_id: UUID,
        published_at: datetime,
    ) -> None:
        with self._session_factory.begin() as session:
            dispatch = session.get(EvaluationCaseDispatchRecord, dispatch_id)
            case_run = session.get(EvaluationCaseRunRecord, case_run_id)
            if dispatch is None or case_run is None:
                raise ValueError("evaluation dispatch or case run was not found")
            dispatch.published_at = published_at
            case_run.task_id = task_id
            case_run.status = EvaluationCaseRunStatus.QUEUED
            run = session.get(EvaluationRunRecord, dispatch.run_id)
            if run is None:
                raise ValueError("evaluation run was not found")
            run.status = EvaluationRunStatus.RUNNING

    def mark_dispatch_failed(
        self,
        dispatch_id: UUID,
        attempts: int,
        available_at: datetime,
        last_error: str,
    ) -> None:
        with self._session_factory.begin() as session:
            dispatch = session.get(EvaluationCaseDispatchRecord, dispatch_id)
            if dispatch is None:
                raise ValueError("evaluation dispatch was not found")
            dispatch.attempts = attempts
            dispatch.available_at = available_at
            dispatch.last_error = last_error

    def update_status_projection(
        self,
        run_id: UUID,
        case_statuses: dict[UUID, EvaluationCaseRunStatus],
        run_status: EvaluationRunStatus,
        finished_at: datetime | None,
    ) -> None:
        with self._session_factory.begin() as session:
            run = session.get(EvaluationRunRecord, run_id)
            if run is None:
                raise ValueError(f"evaluation run was not found: {run_id}")
            records = session.scalars(
                select(EvaluationCaseRunRecord).where(
                    EvaluationCaseRunRecord.run_id == run_id
                )
            ).all()
            if set(case_statuses) != {record.id for record in records}:
                raise ValueError("case status projection does not match run cases")
            for record in records:
                record.status = case_statuses[record.id]
            run.status = run_status
            run.finished_at = finished_at

    @staticmethod
    def _to_run(record: EvaluationRunRecord) -> EvaluationRun:
        return EvaluationRun(
            id=record.id,
            dataset_id=record.dataset_id,
            dataset_version_id=record.dataset_version_id,
            dataset_version_number=record.dataset_version_number,
            config=EvaluationRunConfig.model_validate(record.config),
            status=record.status,
            created_at=record.created_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
        )

    @staticmethod
    def _to_case_run(record: EvaluationCaseRunRecord) -> EvaluationCaseRun:
        return EvaluationCaseRun(
            id=record.id,
            run_id=record.run_id,
            position=record.position,
            case_key=record.case_key,
            task_id=record.task_id,
            status=record.status,
        )

    @staticmethod
    def _to_dispatch(
        record: EvaluationCaseDispatchRecord,
    ) -> EvaluationCaseDispatch:
        return EvaluationCaseDispatch(
            id=record.id,
            case_run_id=record.case_run_id,
            run_id=record.run_id,
            dataset_id=record.dataset_id,
            dataset_version_id=record.dataset_version_id,
            dataset_version_number=record.dataset_version_number,
            case_key=record.case_key,
            attempts=record.attempts,
            available_at=record.available_at,
            published_at=record.published_at,
            failed_at=record.failed_at,
            last_error=record.last_error,
            created_at=record.created_at,
        )


class SqlAlchemyEvaluationCaseResultRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save(self, result: EvaluationCaseResult) -> None:
        with self._session_factory.begin() as session:
            session.add(
                EvaluationCaseResultRecord(
                    id=result.id,
                    run_id=result.run_id,
                    dataset_version_id=result.dataset_version_id,
                    case_key=result.case_key,
                    task_id=result.task_id,
                    agent_result=result.agent_result.model_dump(mode="json"),
                    evaluation=result.evaluation.model_dump(mode="json"),
                    performance=(
                        result.performance.model_dump(mode="json")
                        if result.performance is not None
                        else None
                    ),
                    created_at=result.created_at,
                )
            )

    def get(
        self,
        run_id: UUID,
        case_key: str,
    ) -> EvaluationCaseResult | None:
        with self._session_factory() as session:
            record = session.scalar(
                select(EvaluationCaseResultRecord).where(
                    EvaluationCaseResultRecord.run_id == run_id,
                    EvaluationCaseResultRecord.case_key == case_key,
                )
            )
            if record is None:
                return None
            return EvaluationCaseResult(
                id=record.id,
                run_id=record.run_id,
                dataset_version_id=record.dataset_version_id,
                case_key=record.case_key,
                task_id=record.task_id,
                agent_result=LangGraphAgentRunResult.model_validate(
                    record.agent_result
                ),
                evaluation=AgentCaseEvaluation.model_validate(
                    record.evaluation
                ),
                performance=(
                    EvaluationCasePerformance.model_validate(record.performance)
                    if record.performance is not None
                    else None
                ),
                created_at=record.created_at,
            )

    def list_by_run(self, run_id: UUID) -> list[EvaluationCaseResult]:
        with self._session_factory() as session:
            records = session.scalars(
                select(EvaluationCaseResultRecord)
                .where(EvaluationCaseResultRecord.run_id == run_id)
                .order_by(EvaluationCaseResultRecord.created_at)
            ).all()
            return [self._to_result(record) for record in records]

    @staticmethod
    def _to_result(
        record: EvaluationCaseResultRecord,
    ) -> EvaluationCaseResult:
        return EvaluationCaseResult(
            id=record.id,
            run_id=record.run_id,
            dataset_version_id=record.dataset_version_id,
            case_key=record.case_key,
            task_id=record.task_id,
            agent_result=LangGraphAgentRunResult.model_validate(
                record.agent_result
            ),
            evaluation=AgentCaseEvaluation.model_validate(record.evaluation),
            performance=(
                EvaluationCasePerformance.model_validate(record.performance)
                if record.performance is not None
                else None
            ),
            created_at=record.created_at,
        )


__all__ = [
    "SqlAlchemyEvaluationDatasetRepository",
    "SqlAlchemyEvaluationCaseResultRepository",
    "SqlAlchemyEvaluationRunRepository",
]
