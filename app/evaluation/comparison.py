from uuid import UUID

from pydantic import BaseModel

from app.evaluation.reporting import (
    EvaluationRunReport,
    EvaluationRunReportService,
)
from app.evaluation.results import EvaluationCaseResultRepository
from app.evaluation.runs import EvaluationRunRepository, EvaluationRunStatus


class EvaluationRunComparison(BaseModel):
    baseline_run_id: UUID
    candidate_run_id: UUID
    dataset_version_id: UUID
    baseline_report: EvaluationRunReport
    candidate_report: EvaluationRunReport
    strict_pass_rate_delta: float
    execution_coverage_delta: float
    quality_regressions: list[str]
    quality_improvements: list[str]
    unchanged_passed: list[str]
    unchanged_failed: list[str]
    new_execution_errors: list[str]
    recovered_execution_cases: list[str]
    unchanged_execution_errors: list[str]


class EvaluationRunComparisonService:
    def __init__(
        self,
        run_repository: EvaluationRunRepository,
        result_repository: EvaluationCaseResultRepository,
    ) -> None:
        self._run_repository = run_repository
        self._result_repository = result_repository
        self._report_service = EvaluationRunReportService(
            run_repository,
            result_repository,
        )

    def compare(
        self,
        baseline_run_id: UUID,
        candidate_run_id: UUID,
    ) -> EvaluationRunComparison:
        if baseline_run_id == candidate_run_id:
            raise ValueError("baseline and candidate runs must be different")
        baseline = self._run_repository.get_run(baseline_run_id)
        candidate = self._run_repository.get_run(candidate_run_id)
        if baseline is None or candidate is None:
            raise ValueError("baseline or candidate evaluation run was not found")
        terminal = {
            EvaluationRunStatus.COMPLETED,
            EvaluationRunStatus.COMPLETED_WITH_ERRORS,
        }
        if baseline.run.status not in terminal or candidate.run.status not in terminal:
            raise ValueError("only completed evaluation runs can be compared")
        if baseline.run.dataset_version_id != candidate.run.dataset_version_id:
            raise ValueError(
                "evaluation runs must use the same dataset version"
            )
        baseline_keys = {item.case_key for item in baseline.case_runs}
        candidate_keys = {item.case_key for item in candidate.case_runs}
        if baseline_keys != candidate_keys:
            raise ValueError("evaluation runs do not contain the same case set")

        baseline_results = {
            result.case_key: result
            for result in self._result_repository.list_by_run(baseline_run_id)
        }
        candidate_results = {
            result.case_key: result
            for result in self._result_repository.list_by_run(candidate_run_id)
        }
        quality_regressions: list[str] = []
        quality_improvements: list[str] = []
        unchanged_passed: list[str] = []
        unchanged_failed: list[str] = []
        new_execution_errors: list[str] = []
        recovered_execution_cases: list[str] = []
        unchanged_execution_errors: list[str] = []

        for case_key in sorted(baseline_keys):
            before = baseline_results.get(case_key)
            after = candidate_results.get(case_key)
            if before is None and after is None:
                unchanged_execution_errors.append(case_key)
            elif before is None:
                recovered_execution_cases.append(case_key)
            elif after is None:
                new_execution_errors.append(case_key)
            elif before.evaluation.passed and not after.evaluation.passed:
                quality_regressions.append(case_key)
            elif not before.evaluation.passed and after.evaluation.passed:
                quality_improvements.append(case_key)
            elif before.evaluation.passed:
                unchanged_passed.append(case_key)
            else:
                unchanged_failed.append(case_key)

        baseline_report = self._report_service.get_report(baseline_run_id)
        candidate_report = self._report_service.get_report(candidate_run_id)
        return EvaluationRunComparison(
            baseline_run_id=baseline_run_id,
            candidate_run_id=candidate_run_id,
            dataset_version_id=baseline.run.dataset_version_id,
            baseline_report=baseline_report,
            candidate_report=candidate_report,
            strict_pass_rate_delta=(
                candidate_report.strict_pass_rate
                - baseline_report.strict_pass_rate
            ),
            execution_coverage_delta=(
                candidate_report.execution_coverage
                - baseline_report.execution_coverage
            ),
            quality_regressions=quality_regressions,
            quality_improvements=quality_improvements,
            unchanged_passed=unchanged_passed,
            unchanged_failed=unchanged_failed,
            new_execution_errors=new_execution_errors,
            recovered_execution_cases=recovered_execution_cases,
            unchanged_execution_errors=unchanged_execution_errors,
        )


__all__ = ["EvaluationRunComparison", "EvaluationRunComparisonService"]
