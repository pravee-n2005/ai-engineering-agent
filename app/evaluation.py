"""Deterministic evaluation for the repository's Python analyzer."""

from pathlib import Path
import tempfile
from typing import TypedDict

from app.tools import _parse_structured_findings, analyze_python_files


FindingKey = tuple[str, str]


class EvaluationResult(TypedDict):
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    passed: bool
    error: str | None


def _calculate_metrics(
    expected: set[FindingKey],
    detected: set[FindingKey],
) -> dict[str, int | float]:
    """Calculate set-based metrics; empty denominators score as 1.0."""
    true_positives = len(expected & detected)
    false_positives = len(detected - expected)
    false_negatives = len(expected - detected)

    precision_denominator = true_positives + false_positives
    recall_denominator = true_positives + false_negatives
    precision = (
        true_positives / precision_denominator
        if precision_denominator
        else 1.0
    )
    recall = (
        true_positives / recall_denominator
        if recall_denominator
        else 1.0
    )

    return {
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "precision": precision,
        "recall": recall,
    }


def evaluate_analyzer() -> EvaluationResult:
    """Run the analyzer on fixed examples and compare category/file pairs."""
    samples = {
        "unused_import.py": "import json\n",
        "dynamic_execution.py": "eval('1 + 1')\n",
        "syntax_error.py": "def broken():\n    return (\n",
        "clean.py": "def add(left, right):\n    return left + right\n",
    }
    expected: set[FindingKey] = {
        ("unused_import", "unused_import.py"),
        ("dynamic_execution", "dynamic_execution.py"),
        ("syntax_error", "syntax_error.py"),
    }

    detected: set[FindingKey] = set()
    error: str | None = None
    with tempfile.TemporaryDirectory() as temporary_directory:
        repository_path = Path(temporary_directory)
        for filename, source in samples.items():
            (repository_path / filename).write_text(source, encoding="utf-8")

        report = analyze_python_files.invoke(
            {"repository_path": str(repository_path)}
        )
        findings, parse_error = _parse_structured_findings(report)
        if parse_error is not None:
            error = parse_error
        elif report.startswith("Error:"):
            error = report
        else:
            for finding in findings:
                category = finding.get("category")
                filename = finding.get("file")
                if not isinstance(category, str) or not isinstance(
                    filename, str
                ):
                    error = "Structured finding is missing a string category or file."
                    break
                detected.add((category, filename))

    metrics = _calculate_metrics(expected, detected)
    return {
        **metrics,
        "passed": (
            error is None
            and metrics["false_positives"] == 0
            and metrics["false_negatives"] == 0
        ),
        "error": error,
    }


def main() -> int:
    """Print the benchmark report and return its process exit code."""
    result = evaluate_analyzer()
    print("Analyzer evaluation")
    print(f"TP: {result['true_positives']}")
    print(f"FP: {result['false_positives']}")
    print(f"FN: {result['false_negatives']}")
    print(f"Precision: {result['precision']:.2f}")
    print(f"Recall: {result['recall']:.2f}")
    print(f"Overall: {'PASS' if result['passed'] else 'FAIL'}")
    if result["error"] is not None:
        print(f"Error: {result['error']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())