import pytest

from app.rag.regression import (
    EvaluationLayer,
    EvaluationSnapshot,
    RAGMetricScores,
    RAGRegressionComparator,
    RegressionComparisonError,
    RegressionPolicy,
)


def scores(**overrides: float) -> RAGMetricScores:
    values = {
        "retrieval_recall": 0.80,
        "mrr": 0.80,
        "hit_rate": 0.80,
        "refusal_accuracy": 0.80,
        "citation_precision": 0.80,
        "citation_recall": 0.80,
        "groundedness": 0.80,
        "correctness": 0.80,
    }
    values.update(overrides)
    return RAGMetricScores(**values)


def snapshot(
    system_version: str,
    metric_scores: RAGMetricScores,
    *,
    dataset_version: str = "support-v1",
    judge_version: str = "judge-v1",
    top_k: int = 3,
) -> EvaluationSnapshot:
    return EvaluationSnapshot(
        system_version=system_version,
        dataset_version=dataset_version,
        generation_model_version="generator-v2",
        prompt_version="prompt-v2",
        judge_version=judge_version,
        top_k=top_k,
        scores=metric_scores,
    )


def policy(maximum_drop: float = 0.05) -> RegressionPolicy:
    return RegressionPolicy(
        maximum_allowed_drop=scores(
            retrieval_recall=maximum_drop,
            mrr=maximum_drop,
            hit_rate=maximum_drop,
            refusal_accuracy=maximum_drop,
            citation_precision=maximum_drop,
            citation_recall=maximum_drop,
            groundedness=maximum_drop,
            correctness=maximum_drop,
        )
    )


def test_regression_report_finds_failed_metrics_and_layers() -> None:
    report = RAGRegressionComparator().compare(
        snapshot("baseline", scores()),
        snapshot(
            "candidate",
            scores(retrieval_recall=0.70, correctness=0.60, mrr=0.77),
        ),
        policy(maximum_drop=0.05),
    )

    assert report.passed is False
    assert report.failed_metrics == ["retrieval_recall", "correctness"]

    by_metric = {item.metric: item for item in report.comparisons}
    assert by_metric["retrieval_recall"].change == pytest.approx(-0.10)
    assert by_metric["retrieval_recall"].layer is EvaluationLayer.RETRIEVAL
    assert by_metric["mrr"].passed is True
    assert by_metric["correctness"].layer is EvaluationLayer.ANSWER_QUALITY


def test_improvement_and_exactly_allowed_drop_pass() -> None:
    report = RAGRegressionComparator().compare(
        snapshot("baseline", scores()),
        snapshot("candidate", scores(mrr=0.90, groundedness=0.75)),
        policy(maximum_drop=0.05),
    )

    assert report.passed is True
    assert report.failed_metrics == []


@pytest.mark.parametrize(
    ("candidate_overrides", "expected_field"),
    [
        ({"dataset_version": "support-v2"}, "dataset_version"),
        ({"judge_version": "judge-v2"}, "judge_version"),
        ({"top_k": 5}, "top_k"),
    ],
)
def test_incompatible_snapshots_are_rejected(
    candidate_overrides: dict[str, object],
    expected_field: str,
) -> None:
    baseline = snapshot("baseline", scores())
    candidate = snapshot("candidate", scores(), **candidate_overrides)

    with pytest.raises(RegressionComparisonError, match=expected_field):
        RAGRegressionComparator().compare(baseline, candidate, policy())
