from pathlib import Path
import subprocess
import sys

import pytest

from app.evaluation import _calculate_metrics, evaluate_analyzer, main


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


def test_cli_prints_report_and_exits_successfully():
    project_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "app.evaluation"],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "TP: 3" in result.stdout
    assert "FP: 0" in result.stdout
    assert "FN: 0" in result.stdout
    assert "Precision: 1.00" in result.stdout
    assert "Recall: 1.00" in result.stdout
    assert "Overall: PASS" in result.stdout


def test_cli_prints_error_and_returns_failure_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(
        "app.evaluation.evaluate_analyzer",
        lambda: {
            "true_positives": 1,
            "false_positives": 0,
            "false_negatives": 1,
            "precision": 1.0,
            "recall": 0.5,
            "passed": False,
            "error": "simulated benchmark error",
        },
    )

    exit_code = main()

    assert exit_code == 1
    assert capsys.readouterr().out == (
        "Analyzer evaluation\n"
        "TP: 1\n"
        "FP: 0\n"
        "FN: 1\n"
        "Precision: 1.00\n"
        "Recall: 0.50\n"
        "Overall: FAIL\n"
        "Error: simulated benchmark error\n"
    )