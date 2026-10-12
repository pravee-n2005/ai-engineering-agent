import pytest

from app.evaluation import _calculate_metrics, evaluate_analyzer


def test_evaluate_analyzer_finds_all_expected_examples():
    result = evaluate_analyzer()

    assert result == {
        "true_positives": 3,
        "false_positives": 0,
        "false_negatives": 0,
        "precision": 1.0,
        "recall": 1.0,
        "passed": True,
        "error": None,
    }


def test_calculate_metrics_counts_true_and_false_findings():
    expected = {("unused_import", "one.py"), ("syntax_error", "two.py")}
    detected = {("unused_import", "one.py"), ("dynamic_execution", "three.py")}

    metrics = _calculate_metrics(expected, detected)

    assert metrics == {
        "true_positives": 1,
        "false_positives": 1,
        "false_negatives": 1,
        "precision": 0.5,
        "recall": 0.5,
    }


@pytest.mark.parametrize(
    "expected,detected,precision,recall",
    [
        (set(), set(), 1.0, 1.0),
        ({("unused_import", "one.py")}, set(), 1.0, 0.0),
        (set(), {("unused_import", "one.py")}, 0.0, 1.0),
    ],
)
def test_calculate_metrics_handles_zero_denominators(
    expected,
    detected,
    precision,
    recall,
):
    metrics = _calculate_metrics(expected, detected)

    assert metrics["precision"] == precision
    assert metrics["recall"] == recall