from datetime import datetime
from typing import Protocol
from collections.abc import Awaitable

from app.clients.http_client import ExternalJsonClient
from enum import StrEnum

from pydantic import BaseModel, Field


class IncidentNotFoundError(Exception):
    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"synthetic incident was not found: {task_id}")


class IncidentNotRetryableError(Exception):
    def __init__(self, task_id: str, status: str) -> None:
        super().__init__(f"task {task_id} in status {status} cannot be retried")


class SyntheticTaskStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class DependencyEvidence(BaseModel):
    task_id: str = Field(min_length=1)
    status: SyntheticTaskStatus
    delay_minutes: int = Field(default=0, ge=0)


class LogEvidence(BaseModel):
    timestamp: datetime
    level: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ResourceMetricSample(BaseModel):
    timestamp: datetime
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    input_records_per_second: float = Field(ge=0)
    output_records_per_second: float = Field(ge=0)


class SyntheticIncident(BaseModel):
    """Raw observable facts; expected root-cause labels live elsewhere."""

    task_id: str = Field(min_length=1)
    status: SyntheticTaskStatus
    delay_minutes: int = Field(default=0, ge=0)
    dependencies: list[DependencyEvidence] = Field(default_factory=list)
    logs: list[LogEvidence] = Field(default_factory=list)
    resource_metrics: list[ResourceMetricSample] = Field(default_factory=list)


class SyntheticRetryResult(BaseModel):
    operation_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    retry_number: int = Field(ge=1)
    status: str = "QUEUED"


class IncidentProvider(Protocol):
    """Operational data contract consumed by diagnostic tools.

    Keeping this contract separate from the Agent means the same tools can
    run against a fixture catalog in tests or a real task platform in
    production.
    """

    def get(self, task_id: str) -> SyntheticIncident | Awaitable[SyntheticIncident]: ...

    def retry(self, task_id: str, operation_id: str) -> SyntheticRetryResult | Awaitable[SyntheticRetryResult]: ...


class HttpOperationalDataProvider:
    """Adapter for the production task/log/metrics platform.

    The upstream service returns the same evidence envelope as
    ``SyntheticIncident``. This keeps the Agent tools stable while allowing
    the data source to be replaced without changing the graph.
    """

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str = "",
        timeout_seconds: float = 5.0,
    ) -> None:
        self._client = ExternalJsonClient(
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else None,
        )

    async def get(self, task_id: str) -> SyntheticIncident:
        data = await self._client.get_json_object(f"/v1/tasks/{task_id}/evidence")
        return SyntheticIncident.model_validate(data)

    async def retry(self, task_id: str, operation_id: str) -> SyntheticRetryResult:
        data = await self._client.post_json_object(
            f"/v1/tasks/{task_id}/retry",
            {"operation_id": operation_id},
        )
        return SyntheticRetryResult.model_validate(data)


class SyntheticIncidentCatalog:
    def __init__(self, incidents: list[SyntheticIncident]) -> None:
        self._incidents: dict[str, SyntheticIncident] = {}
        self._retry_results: dict[str, SyntheticRetryResult] = {}
        self._retry_counts: dict[str, int] = {}
        for incident in incidents:
            if incident.task_id in self._incidents:
                raise ValueError(
                    f"duplicate synthetic task_id: {incident.task_id}"
                )
            self._incidents[incident.task_id] = incident.model_copy(deep=True)

    def get(self, task_id: str) -> SyntheticIncident:
        incident = self._incidents.get(task_id)
        if incident is None:
            raise IncidentNotFoundError(task_id)
        return incident.model_copy(deep=True)

    def retry(self, task_id: str, operation_id: str) -> SyntheticRetryResult:
        incident = self.get(task_id)
        if incident.status is not SyntheticTaskStatus.FAILED:
            raise IncidentNotRetryableError(task_id, incident.status.value)
        existing = self._retry_results.get(operation_id)
        if existing is not None:
            if existing.task_id != task_id:
                raise ValueError("operation_id belongs to a different task")
            return existing.model_copy(deep=True)
        retry_number = self._retry_counts.get(task_id, 0) + 1
        result = SyntheticRetryResult(
            operation_id=operation_id,
            task_id=task_id,
            retry_number=retry_number,
        )
        self._retry_counts[task_id] = retry_number
        self._retry_results[operation_id] = result
        return result.model_copy(deep=True)


def build_default_incident_catalog() -> SyntheticIncidentCatalog:
    return SyntheticIncidentCatalog(
        [
            SyntheticIncident(
                task_id="orders-producer",
                status=SyntheticTaskStatus.SUCCESS,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 9, 55, 0),
                        level="INFO",
                        message="Production batch completed successfully.",
                    )
                ],
            ),
            SyntheticIncident(
                task_id="daily-revenue",
                status=SyntheticTaskStatus.FAILED,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 9, 58, 0),
                        level="ERROR",
                        message="Column payment_amount does not exist.",
                    )
                ],
            ),
            SyntheticIncident(
                task_id="unexplained-latency",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=25,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 0, 0),
                        level="INFO",
                        message="Task is processing the current input partition.",
                    )
                ],
                resource_metrics=[
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 9, 55, 0),
                        cpu_percent=42.0,
                        memory_percent=51.0,
                        input_records_per_second=500.0,
                        output_records_per_second=495.0,
                    ),
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 10, 0, 0),
                        cpu_percent=44.0,
                        memory_percent=52.0,
                        input_records_per_second=505.0,
                        output_records_per_second=500.0,
                    ),
                ],
            ),
            SyntheticIncident(
                task_id="kafka-orders-consumer",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=35,
                dependencies=[
                    DependencyEvidence(
                        task_id="orders-producer",
                        status=SyntheticTaskStatus.SUCCESS,
                    )
                ],
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 0, 0),
                        level="WARN",
                        message=(
                            "Consumer group lag reached 120000 and continues "
                            "increasing."
                        ),
                    )
                ],
                resource_metrics=[
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 9, 50, 0),
                        cpu_percent=94.0,
                        memory_percent=72.0,
                        input_records_per_second=1000.0,
                        output_records_per_second=620.0,
                    ),
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 9, 55, 0),
                        cpu_percent=96.0,
                        memory_percent=74.0,
                        input_records_per_second=1010.0,
                        output_records_per_second=610.0,
                    ),
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 10, 0, 0),
                        cpu_percent=97.0,
                        memory_percent=75.0,
                        input_records_per_second=1020.0,
                        output_records_per_second=600.0,
                    ),
                ],
            ),
            SyntheticIncident(
                task_id="order-detail-sync",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=45,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 3, 0),
                        level="ERROR",
                        message=(
                            "Database connection timed out after 30 seconds; "
                            "retrying batch read."
                        ),
                    )
                ],
            ),
            SyntheticIncident(
                task_id="daily-order-summary",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=45,
                dependencies=[
                    DependencyEvidence(
                        task_id="order-detail-sync",
                        status=SyntheticTaskStatus.RUNNING,
                        delay_minutes=45,
                    )
                ],
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 5, 0),
                        level="INFO",
                        message="Waiting for unfinished upstream dependencies.",
                    )
                ],
            ),
            SyntheticIncident(
                task_id="inventory-snapshot",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=50,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 8, 0),
                        level="INFO",
                        message=(
                            "Snapshot generation is still processing the "
                            "current partition."
                        ),
                    )
                ],
            ),
            SyntheticIncident(
                task_id="inventory-report",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=50,
                dependencies=[
                    DependencyEvidence(
                        task_id="inventory-snapshot",
                        status=SyntheticTaskStatus.RUNNING,
                        delay_minutes=50,
                    )
                ],
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 10, 0),
                        level="INFO",
                        message=(
                            "Waiting for inventory-snapshot to complete."
                        ),
                    )
                ],
            ),
            SyntheticIncident(
                task_id="customer-feature-build",
                status=SyntheticTaskStatus.RUNNING,
                delay_minutes=40,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 12, 0),
                        level="WARN",
                        message=(
                            "Executor memory pressure caused repeated disk "
                            "spills while processing feature partitions."
                        ),
                    )
                ],
                resource_metrics=[
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 10, 0, 0),
                        cpu_percent=71.0,
                        memory_percent=94.0,
                        input_records_per_second=820.0,
                        output_records_per_second=510.0,
                    ),
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 10, 5, 0),
                        cpu_percent=73.0,
                        memory_percent=97.0,
                        input_records_per_second=825.0,
                        output_records_per_second=390.0,
                    ),
                    ResourceMetricSample(
                        timestamp=datetime(2026, 11, 17, 10, 10, 0),
                        cpu_percent=70.0,
                        memory_percent=98.0,
                        input_records_per_second=830.0,
                        output_records_per_second=260.0,
                    ),
                ],
            ),
            SyntheticIncident(
                task_id="finance-daily-export",
                status=SyntheticTaskStatus.FAILED,
                logs=[
                    LogEvidence(
                        timestamp=datetime(2026, 11, 17, 10, 15, 0),
                        level="ERROR",
                        message=(
                            "Access denied for service account data-pipeline "
                            "when reading table finance.secure_payments."
                        ),
                    )
                ],
            ),
        ]
    )


__all__ = [
    "DependencyEvidence",
    "IncidentNotFoundError",
    "IncidentNotRetryableError",
    "LogEvidence",
    "ResourceMetricSample",
    "SyntheticIncident",
    "SyntheticIncidentCatalog",
    "SyntheticRetryResult",
    "SyntheticTaskStatus",
    "build_default_incident_catalog",
]
