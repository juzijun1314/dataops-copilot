from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator

from app.evaluation.models import AgentEvaluationCase


class EvaluationDatasetNotFoundError(Exception):
    def __init__(self, dataset_id: UUID) -> None:
        self.dataset_id = dataset_id
        super().__init__(f"Evaluation dataset not found: {dataset_id}")


class EvaluationDatasetVersionNotFoundError(Exception):
    def __init__(self, version_id: UUID) -> None:
        self.version_id = version_id
        super().__init__(f"Evaluation dataset version not found: {version_id}")


class EvaluationDataset(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class EvaluationDatasetVersion(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    dataset_id: UUID
    version_number: int = Field(ge=1)
    cases: list[AgentEvaluationCase] = Field(min_length=1)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC).replace(tzinfo=None)
    )

    @model_validator(mode="after")
    def validate_unique_case_ids(self) -> "EvaluationDatasetVersion":
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("dataset version contains duplicate case IDs")
        return self


class CreatedEvaluationDataset(BaseModel):
    dataset: EvaluationDataset
    initial_version: EvaluationDatasetVersion


class EvaluationDatasetRepository(Protocol):
    def create_dataset_with_version(
        self,
        dataset: EvaluationDataset,
        version: EvaluationDatasetVersion,
    ) -> None: ...

    def get_dataset(self, dataset_id: UUID) -> EvaluationDataset | None: ...

    def add_version(self, version: EvaluationDatasetVersion) -> None: ...

    def get_version(
        self,
        dataset_id: UUID,
        version_number: int,
    ) -> EvaluationDatasetVersion | None: ...

    def get_latest_version(
        self,
        dataset_id: UUID,
    ) -> EvaluationDatasetVersion | None: ...

    def get_version_by_id(
        self,
        version_id: UUID,
    ) -> EvaluationDatasetVersion | None: ...

    def get_case(
        self,
        dataset_version_id: UUID,
        case_key: str,
    ) -> AgentEvaluationCase | None: ...


class InMemoryEvaluationDatasetRepository:
    def __init__(self) -> None:
        self._datasets: dict[UUID, EvaluationDataset] = {}
        self._versions: dict[tuple[UUID, int], EvaluationDatasetVersion] = {}

    def create_dataset_with_version(
        self,
        dataset: EvaluationDataset,
        version: EvaluationDatasetVersion,
    ) -> None:
        if dataset.id in self._datasets:
            raise ValueError(f"evaluation dataset already exists: {dataset.id}")
        key = (version.dataset_id, version.version_number)
        if key in self._versions:
            raise ValueError(
                "evaluation dataset version already exists: "
                f"{version.dataset_id}/v{version.version_number}"
            )
        self._datasets[dataset.id] = dataset.model_copy(deep=True)
        self._versions[key] = version.model_copy(deep=True)

    def get_dataset(self, dataset_id: UUID) -> EvaluationDataset | None:
        dataset = self._datasets.get(dataset_id)
        return None if dataset is None else dataset.model_copy(deep=True)

    def add_version(self, version: EvaluationDatasetVersion) -> None:
        key = (version.dataset_id, version.version_number)
        if key in self._versions:
            raise ValueError(
                "evaluation dataset version already exists: "
                f"{version.dataset_id}/v{version.version_number}"
            )
        self._versions[key] = version.model_copy(deep=True)

    def get_version(
        self,
        dataset_id: UUID,
        version_number: int,
    ) -> EvaluationDatasetVersion | None:
        version = self._versions.get((dataset_id, version_number))
        return None if version is None else version.model_copy(deep=True)

    def get_latest_version(
        self,
        dataset_id: UUID,
    ) -> EvaluationDatasetVersion | None:
        versions = [
            version
            for (stored_dataset_id, _), version in self._versions.items()
            if stored_dataset_id == dataset_id
        ]
        if not versions:
            return None
        latest = max(versions, key=lambda item: item.version_number)
        return latest.model_copy(deep=True)

    def get_version_by_id(
        self,
        version_id: UUID,
    ) -> EvaluationDatasetVersion | None:
        for version in self._versions.values():
            if version.id == version_id:
                return version.model_copy(deep=True)
        return None

    def get_case(
        self,
        dataset_version_id: UUID,
        case_key: str,
    ) -> AgentEvaluationCase | None:
        for version in self._versions.values():
            if version.id != dataset_version_id:
                continue
            for case in version.cases:
                if case.case_id == case_key:
                    return case.model_copy(deep=True)
        return None


class EvaluationDatasetService:
    def __init__(self, repository: EvaluationDatasetRepository) -> None:
        self._repository = repository

    def create_dataset(
        self,
        name: str,
        cases: list[AgentEvaluationCase],
        description: str = "",
    ) -> CreatedEvaluationDataset:
        dataset = EvaluationDataset(name=name, description=description)
        initial_version = EvaluationDatasetVersion(
            dataset_id=dataset.id,
            version_number=1,
            cases=cases,
        )
        self._repository.create_dataset_with_version(dataset, initial_version)
        return CreatedEvaluationDataset(
            dataset=dataset,
            initial_version=initial_version,
        )

    def create_version(
        self,
        dataset_id: UUID,
        cases: list[AgentEvaluationCase],
    ) -> EvaluationDatasetVersion:
        if self._repository.get_dataset(dataset_id) is None:
            raise EvaluationDatasetNotFoundError(dataset_id)
        latest = self._repository.get_latest_version(dataset_id)
        next_version_number = 1 if latest is None else latest.version_number + 1
        version = EvaluationDatasetVersion(
            dataset_id=dataset_id,
            version_number=next_version_number,
            cases=cases,
        )
        self._repository.add_version(version)
        return version

    def get_version(
        self,
        dataset_id: UUID,
        version_number: int,
    ) -> EvaluationDatasetVersion:
        version = self._repository.get_version(dataset_id, version_number)
        if version is None:
            raise EvaluationDatasetNotFoundError(dataset_id)
        return version

    def get_case(
        self,
        dataset_version_id: UUID,
        case_key: str,
    ) -> AgentEvaluationCase:
        case = self._repository.get_case(dataset_version_id, case_key)
        if case is None:
            raise ValueError(
                "evaluation case was not found: "
                f"{dataset_version_id}/{case_key}"
            )
        return case

    def get_version_by_id(self, version_id: UUID) -> EvaluationDatasetVersion:
        version = self._repository.get_version_by_id(version_id)
        if version is None:
            raise EvaluationDatasetVersionNotFoundError(version_id)
        return version


__all__ = [
    "CreatedEvaluationDataset",
    "EvaluationDataset",
    "EvaluationDatasetNotFoundError",
    "EvaluationDatasetVersionNotFoundError",
    "EvaluationDatasetRepository",
    "EvaluationDatasetService",
    "EvaluationDatasetVersion",
    "InMemoryEvaluationDatasetRepository",
]
