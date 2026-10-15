from pathlib import Path
import subprocess
import json

import pytest

from app.config import ProjectConfig
from app.tools import (
    _parse_structured_findings,
    apply_patch,
    discover_files,
    discover_repository,
    analyze_python_files,
    analyze_repository,
    git_log,
    git_status,
    propose_patch,
    read_file,
    repository_overview,
    run_tests,
    search_code,
    verify_finding,
    verify_patch,
)


def test_project_config_accepts_existing_directory(tmp_path):
    config = ProjectConfig(str(tmp_path))

    assert config.repository_path == tmp_path.resolve()


def test_project_config_rejects_missing_directory(tmp_path):
    missing_path = tmp_path / "does-not-exist"

    try:
        ProjectConfig(str(missing_path))
        assert False, "Expected ValueError"
    except ValueError as error:
        assert "does not exist" in str(error)


def test_discover_files_ignores_sensitive_and_generated_files(tmp_path):
    (tmp_path / "main.py").write_text(
        "print('hello')",
        encoding="utf-8",
    )

    (tmp_path / ".env").write_text(
        "SECRET=value",
        encoding="utf-8",
    )

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(
        "git config",
        encoding="utf-8",
    )

    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "test.py").write_text(
        "test",
        encoding="utf-8",
    )

    files = discover_files(ProjectConfig(str(tmp_path)))

    assert "main.py" in files
    assert ".env" not in files
    assert ".git/config" not in files
    assert ".venv/test.py" not in files


def test_search_code_finds_matching_lines(tmp_path):
    source = tmp_path / "example.py"

    source.write_text(
        """
def hello():
    return "hello world"


def goodbye():
    return "goodbye"
""",
        encoding="utf-8",
    )

    from app.tools import search_code

    result = search_code.invoke(
        {
            "repository_path": str(tmp_path),
            "query": "hello",
        }
    )

    assert "example.py" in result
    assert "hello" in result


@pytest.mark.parametrize(
    "tool,arguments",
    [
        (discover_repository, {}),
        (read_file, {"filename": "example.py"}),
        (search_code, {"query": "example"}),
        (git_status, {}),
        (git_log, {}),
        (run_tests, {}),
    ],
)
def test_tools_return_error_for_nonexistent_repository(
    tmp_path,
    tool,
    arguments,
):
    repository_path = tmp_path / "does-not-exist"

    result = tool.invoke(
        {
            "repository_path": str(repository_path),
            **arguments,
        }
    )

    assert result.startswith("Error:")
    assert "does not exist" in result


def test_repository_overview_reports_project_landmarks_and_nested_files(
    tmp_path,
):
    (tmp_path / "README.md").write_text("Project details", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]", encoding="utf-8")
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")
    nested = tmp_path / "src" / "package"
    nested.mkdir(parents=True)
    (nested / "module.py").write_text("value = 1", encoding="utf-8")

    result = repository_overview.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Accessible files: 4" in result
    assert "Top-level entries: README.md, main.py, pyproject.toml, src/" in result
    assert "Project manifests: pyproject.toml" in result
    assert "Likely entry points: main.py" in result
    assert "README: README.md" in result


def test_repository_overview_handles_empty_repository(tmp_path):
    result = repository_overview.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Accessible files: 0" in result
    assert "Top-level entries: none" in result
    assert "Project manifests: none" in result
    assert "Likely entry points: none" in result
    assert "README: none" in result


def test_repository_overview_returns_error_for_nonexistent_repository(
    tmp_path,
):
    result = repository_overview.invoke(
        {"repository_path": str(tmp_path / "does-not-exist")}
    )

    assert result.startswith("Error:")
    assert "does not exist" in result


def test_analyze_python_files_reports_success_for_valid_python(tmp_path):
    (tmp_path / "valid.py").write_text(
        "def greet(name):\n    return f'Hello, {name}'\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "syntax scan passed" in result
    assert "1 accessible Python file(s) checked" in result


def test_analyze_python_files_reports_syntax_error_line(tmp_path):
    (tmp_path / "broken.py").write_text(
        "def broken():\n    return (\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax errors found" in result
    assert "broken.py:2:" in result
    assert "'(' was never closed" in result
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])
    assert findings == [
        {
            "category": "syntax_error",
            "severity": "error",
            "file": "broken.py",
            "line": 2,
            "evidence": "'(' was never closed",
            "recommendation": (
                "Correct the syntax at or near this location, then "
                "rerun the Python syntax scan."
            ),
            "verification_status": "not_fixed",
        }
    ]


def test_analyze_python_files_reports_unused_aliased_imports(tmp_path):
    (tmp_path / "imports.py").write_text(
        "import unused_module as unused_alias\n"
        "from package.module import item as unused_item\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert [finding["category"] for finding in findings] == [
        "unused_import",
        "unused_import",
    ]
    assert [finding["line"] for finding in findings] == [1, 2]
    assert "unused_alias" in findings[0]["evidence"]
    assert "unused_item" in findings[1]["evidence"]


def test_analyze_python_files_does_not_report_used_or_future_imports(tmp_path):
    (tmp_path / "imports.py").write_text(
        "from __future__ import annotations\n"
        "import json as json_alias\n"
        "from pathlib import Path as PathAlias\n"
        "payload = json_alias.dumps(PathAlias('.').name)\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "syntax scan passed" in result
    assert "Structured findings (JSON)" not in result


def test_analyze_python_files_reports_eval_and_exec_as_warnings(tmp_path):
    (tmp_path / "dynamic.py").write_text(
        "eval(user_input)\nexec(source)\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert [finding["category"] for finding in findings] == [
        "dynamic_execution",
        "dynamic_execution",
    ]
    assert [finding["severity"] for finding in findings] == [
        "warning",
        "warning",
    ]
    assert [finding["line"] for finding in findings] == [1, 2]
    assert findings[0]["evidence"] == "eval(user_input)"
    assert findings[1]["evidence"] == "exec(source)"


def test_analyze_python_files_skips_unused_imports_with_dynamic_access(
    tmp_path,
):
    (tmp_path / "dynamic_imports.py").write_text(
        "import accessed_module\n"
        "import unused_module\n"
        "eval(user_input)\n"
        "globals()\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert not [
        finding for finding in findings
        if finding["category"] == "unused_import"
    ]
    assert sum(
        finding["category"] == "dynamic_execution" for finding in findings
    ) == 1


def test_analyze_python_files_skips_imports_when_dynamic_code_is_unknown(
    tmp_path,
):
    (tmp_path / "dynamic_imports.py").write_text(
        "import possibly_used\nexec(source)\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert [finding["category"] for finding in findings] == [
        "dynamic_execution"
    ]


def test_analyze_python_files_skips_import_checks_with_locals_access(
    tmp_path,
):
    (tmp_path / "scoped_locals.py").write_text(
        "import module_import\n"
        "def inspect_local_scope():\n"
        "    import local_import\n"
        "    locals()\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "syntax scan passed" in result
    assert "Structured findings (JSON)" not in result


def test_analyze_python_files_handles_shadowed_names_conservatively(
    tmp_path,
):
    (tmp_path / "scopes.py").write_text(
        "import shadowed_name\n"
        "import genuinely_unused\n"
        "import nested_used\n"
        "def uses_parameter(shadowed_name):\n"
        "    return shadowed_name\n"
        "def uses_nested_import():\n"
        "    return nested_used.value\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])
    unused_findings = [
        finding for finding in findings
        if finding["category"] == "unused_import"
    ]

    assert len(unused_findings) == 1
    assert "genuinely_unused" in unused_findings[0]["evidence"]


def test_analyze_python_files_skips_quality_checks_for_invalid_syntax(
    tmp_path,
):
    (tmp_path / "broken.py").write_text(
        "import unused_module\neval(source\n",
        encoding="utf-8",
    )

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert [finding["category"] for finding in findings] == ["syntax_error"]


def test_analyze_python_files_reports_finding_without_line_number(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "broken.py").write_text("invalid\n", encoding="utf-8")

    def parse_without_location(source, filename=None):
        raise SyntaxError("synthetic parser error")

    monkeypatch.setattr("app.tools.ast.parse", parse_without_location)

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])

    assert findings[0]["file"] == "broken.py"
    assert findings[0]["line"] is None
    assert findings[0]["evidence"] == "synthetic parser error"


def test_analyze_python_files_continues_after_invalidly_encoded_file(
    tmp_path,
):
    (tmp_path / "invalid_encoding.py").write_bytes(b"\xff\xfe")
    (tmp_path / "valid.py").write_text("eval('1')\n", encoding="utf-8")

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax scan incomplete" in result
    assert "invalid_encoding.py" in result
    assert "1 of 2 accessible Python file(s)" in result
    findings = json.loads(result.split("Structured findings (JSON):\n", 1)[1])
    assert [finding["category"] for finding in findings] == [
        "dynamic_execution"
    ]
    assert findings[0]["file"] == "valid.py"


def test_analyze_python_files_reports_no_python_files(tmp_path):
    (tmp_path / "README.md").write_text("No source yet.", encoding="utf-8")

    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert result == (
        "No accessible Python files found; syntax scan not performed."
    )


def test_analyze_python_files_returns_error_for_nonexistent_repository(
    tmp_path,
):
    result = analyze_python_files.invoke(
        {"repository_path": str(tmp_path / "does-not-exist")}
    )

    assert result.startswith("Error:")
    assert "does not exist" in result


def test_analyze_repository_reports_clean_python_and_git_status(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "main.py").write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    def mock_git_run(command, **kwargs):
        stdout = "main\n" if command[1] == "branch" else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Repository Overview" in result
    assert "Python Syntax Analysis" in result
    assert "Check passed: Python syntax scan passed" in result
    assert "Git Status" in result
    assert "Current branch: main" in result
    assert "Summary" in result
    assert "does not establish that the repository is bug-free" in result


def test_analyze_repository_reports_non_git_directory_and_keeps_findings(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "broken.py").write_text(
        "def broken():\n    return (\n",
        encoding="utf-8",
    )

    def mock_git_run(command, **kwargs):
        raise subprocess.CalledProcessError(
            128,
            command,
            stderr="fatal: not a git repository",
        )

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    git_result = git_status.invoke(
        {"repository_path": str(tmp_path)}
    )
    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert git_result == "Not a Git repository; Git status is unavailable."
    assert "Python syntax errors detected" in result
    assert "broken.py:2:" in result
    assert "Git Status" in result
    assert "Not a Git repository; Git status is unavailable." in result
    assert "Target directory is not a Git repository" in result
    assert "Check could not be completed" not in result
    assert "Error running Git" not in result
    assert "not a git repository" in result.lower()
    assert "Repository Overview" in result


def test_analyze_repository_handles_git_unavailable_without_losing_findings(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "valid.py").write_text("value = 1\n", encoding="utf-8")

    def mock_git_run(command, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax scan passed" in result
    assert "Git is not installed or not available" in result
    assert "Repository Overview" in result


def test_analyze_repository_reports_clean_repository_without_quality_findings(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "main.py").write_text("print('hello')\n", encoding="utf-8")

    def mock_git_run(command, **kwargs):
        stdout = "main\n" if command[1] == "branch" else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax scan passed" in result
    assert "Code Quality Findings" in result
    assert "No code quality findings detected" in result
    assert "Summary" in result


def test_analyze_repository_summarizes_warning_findings(tmp_path, monkeypatch):
    (tmp_path / "warnings.py").write_text(
        "import unused_module\n",
        encoding="utf-8",
    )

    def mock_git_run(command, **kwargs):
        stdout = "main\n" if command[1] == "branch" else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Code Quality Findings" in result
    assert "warnings: 1" in result
    assert "unused_import" in result
    assert "verification_status: not_fixed" in result
    summary = result.split("Summary\n", 1)[1]
    assert "Code quality findings: warnings: 1" in summary


def test_analyze_repository_keeps_syntax_errors_separate_from_quality_findings(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "broken.py").write_text(
        "def broken():\n    return (\n",
        encoding="utf-8",
    )

    def mock_git_run(command, **kwargs):
        stdout = "main\n" if command[1] == "branch" else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax errors detected" in result
    assert "syntax_error" in result
    assert "Code Quality Findings" in result
    assert "No code quality findings detected" in result


def test_parse_structured_findings_rejects_non_dictionary_entries():
    report = (
        "Python syntax scan passed: 1 file checked.\n"
        "Structured findings (JSON):\n"
        "[{\"category\": \"unused_import\"}, \"bad\"]"
    )

    findings, error = _parse_structured_findings(report)

    assert findings == []
    assert error == "Structured findings list contains non-dictionary entries."


def test_parse_structured_findings_preserves_valid_findings():
    report = (
        "Python syntax scan passed: 1 file checked.\n"
        "Structured findings (JSON):\n"
        "[{\"category\": \"unused_import\", \"severity\": \"warning\", "
        "\"file\": \"example.py\", \"line\": 1, \"evidence\": \"import x\", "
        "\"recommendation\": \"remove it\", \"verification_status\": \"not_fixed\"}]"
    )

    findings, error = _parse_structured_findings(report)

    assert error is None
    assert findings == [
        {
            "category": "unused_import",
            "severity": "warning",
            "file": "example.py",
            "line": 1,
            "evidence": "import x",
            "recommendation": "remove it",
            "verification_status": "not_fixed",
        }
    ]


def test_verify_finding_reports_still_present(tmp_path):
    (tmp_path / "sample.py").write_text(
        "import unused_module\n",
        encoding="utf-8",
    )

    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": (
                "Imported binding 'unused_module' is not referenced: "
                "import unused_module"
            ),
        }
    )

    assert result == "still_present"


def test_verify_finding_reports_not_reproduced(tmp_path):
    (tmp_path / "sample.py").write_text("value = 1\n", encoding="utf-8")

    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": (
                "Imported binding 'unused_module' is not referenced: "
                "import unused_module"
            ),
        }
    )

    assert result.startswith("not_reproduced")
    assert "does not prove the issue was fixed" in result


def test_verify_finding_returns_inconclusive_for_invalid_path(tmp_path):
    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path / "missing"),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": "unused",
        }
    )

    assert result.startswith("inconclusive")
    assert "repository path" in result.lower()


def test_verify_finding_returns_inconclusive_for_incomplete_scan(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "sample.py").write_text("import unused_module\n", encoding="utf-8")

    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: (
            "Python syntax scan incomplete: unable to read 1 of 1 accessible "
            "Python file(s)."
        ),
    )

    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": "Imported binding 'unused_module' is not referenced: import unused_module",
        }
    )

    assert result.startswith("inconclusive")
    assert "incomplete" in result.lower()


def test_verify_patch_reports_passing_tests_and_remaining_finding(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "sample.py").write_text("import unused_module\n", encoding="utf-8")

    monkeypatch.setattr(
        "app.tools.run_tests.func",
        lambda **kwargs: "Command: pytest\nExit code: 0\n\nSTDOUT:\n4 passed\n",
    )
    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: (
            "Python syntax scan passed: 1 accessible Python file(s) checked; "
            "no syntax errors found.\n"
            "Structured findings (JSON):\n"
            "[{\"category\": \"unused_import\", \"severity\": \"warning\", "
            "\"file\": \"sample.py\", \"line\": 1, \"evidence\": \"Imported binding 'unused_module' is not referenced: import unused_module\", "
            "\"recommendation\": \"Remove the import if it is not needed.\", \"verification_status\": \"not_fixed\"}]"
        ),
    )

    result = verify_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "category": "unused_import",
            "evidence": "Imported binding 'unused_module' is not referenced: import unused_module",
        }
    )
    payload = json.loads(result)

    assert payload["tests_status"] == "passed"
    assert payload["finding_status"] == "still_present"
    assert "not prove the repository is bug-free" in payload["tests_explanation"].lower()


def test_verify_patch_reports_failing_tests_and_not_reproduced_finding(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "sample.py").write_text("value = 1\n", encoding="utf-8")

    monkeypatch.setattr(
        "app.tools.run_tests.func",
        lambda **kwargs: "Command: pytest\nExit code: 1\n\nSTDOUT:\n1 failed\n",
    )
    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: (
            "Python syntax scan passed: 1 accessible Python file(s) checked; "
            "no syntax errors found."
        ),
    )

    result = verify_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "category": "unused_import",
            "evidence": "Imported binding 'unused_module' is not referenced: import unused_module",
        }
    )
    payload = json.loads(result)

    assert payload["tests_status"] == "failed"
    assert payload["finding_status"] == "not_reproduced"
    assert "not prove the issue was fixed" in payload["finding_explanation"].lower()


def test_verify_patch_rejects_invalid_path(tmp_path):
    result = verify_patch.invoke(
        {
            "repository_path": str(tmp_path / "missing"),
            "file_path": "sample.py",
            "category": "unused_import",
            "evidence": "unused",
        }
    )
    payload = json.loads(result)

    assert payload["tests_status"] == "inconclusive"
    assert payload["finding_status"] == "inconclusive"


def test_verify_patch_reports_inconclusive_when_analysis_is_incomplete(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "sample.py").write_text("import unused_module\n", encoding="utf-8")

    monkeypatch.setattr(
        "app.tools.run_tests.func",
        lambda **kwargs: "Command: pytest\nExit code: 0\n\nSTDOUT:\npassed\n",
    )
    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: (
            "Python syntax scan incomplete: unable to read 1 of 1 accessible "
            "Python file(s)."
        ),
    )

    result = verify_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "category": "unused_import",
            "evidence": "Imported binding 'unused_module' is not referenced: import unused_module",
        }
    )
    payload = json.loads(result)

    assert payload["tests_status"] == "passed"
    assert payload["finding_status"] == "inconclusive"
    assert "incomplete" in payload["finding_explanation"].lower()


def test_verify_finding_handles_malformed_analysis_output(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "sample.py").write_text("print('hello')\n", encoding="utf-8")

    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: "Python syntax scan passed: 1 file checked.\nStructured findings (JSON):\nnot json",
    )

    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": "unused",
        }
    )

    assert result.startswith("inconclusive")
    assert "parse" in result.lower()


def test_verify_finding_returns_inconclusive_for_syntax_error_with_unreadable_file(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "broken.py").write_text(
        "def broken():\n    return (\n",
        encoding="utf-8",
    )
    (tmp_path / "unreadable.py").write_bytes(b"\xff\xfe")

    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: (
            "Python syntax errors found in 1 of 2 accessible Python file(s):\n"
            "- broken.py:2: '(' was never closed\n"
            "Files not scanned because they could not be read:\n"
            "- unreadable.py\n"
            "Structured findings (JSON):\n"
            "[{\"category\": \"syntax_error\", \"severity\": \"error\", "
            "\"file\": \"broken.py\", \"line\": 2, \"evidence\": \"'(' was never closed\", "
            "\"recommendation\": \"Correct the syntax at or near this location, then rerun the Python syntax scan.\", "
            "\"verification_status\": \"not_fixed\"}]"
        ),
    )

    result = verify_finding.invoke(
        {
            "repository_path": str(tmp_path),
            "category": "unused_import",
            "file": "sample.py",
            "line": 1,
            "evidence": "unused",
        }
    )

    assert result.startswith("inconclusive")
    assert "could not be read" in result.lower()


def test_propose_patch_generates_diff_for_valid_proposal(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "proposed_content": "print('hello world')\n",
        }
    )

    assert "--- sample.py" in result
    assert "+++ sample.py" in result
    assert "print('hello')" in result
    assert "print('hello world')" in result
    assert "Patch proposal only: this change has not been applied" in result


def test_propose_patch_handles_unchanged_content(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "proposed_content": "print('hello')\n",
        }
    )

    assert "No changes proposed" in result
    assert "not been applied" in result


def test_propose_patch_returns_error_for_missing_file(tmp_path):
    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "missing.py",
            "proposed_content": "print('new')\n",
        }
    )

    assert result.startswith("Error:")
    assert "does not exist" in result


def test_propose_patch_rejects_path_traversal(tmp_path):
    (tmp_path / "safe.py").write_text("print('safe')\n", encoding="utf-8")

    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "../outside.py",
            "proposed_content": "print('bad')\n",
        }
    )

    assert result.startswith("Error:")
    assert "path traversal" in result.lower()


def test_propose_patch_rejects_absolute_paths(tmp_path):
    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "/tmp/evil.py",
            "proposed_content": "print('bad')\n",
        }
    )

    assert result.startswith("Error:")
    assert "absolute file paths" in result.lower()


def test_propose_patch_rejects_sensitive_files(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")

    result = propose_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": ".env",
            "proposed_content": "SECRET=2\n",
        }
    )

    assert result.startswith("Error:")
    assert "sensitive" in result.lower()


def test_apply_patch_applies_approved_change(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('hello world')\n",
            "approval": True,
        }
    )

    assert result.startswith("Patch applied successfully")
    assert target.read_text(encoding="utf-8") == "print('hello world')\n"


def test_apply_patch_requires_approval(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('hello world')\n",
            "approval": False,
        }
    )

    assert result.startswith("Error:")
    assert "approval" in result.lower()
    assert target.read_text(encoding="utf-8") == "print('hello')\n"


def test_apply_patch_rejects_missing_approval(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('hello world')\n",
        }
    )

    assert result.startswith("Error:")
    assert "approval" in result.lower()
    assert target.read_text(encoding="utf-8") == "print('hello')\n"


def test_apply_patch_rejects_stale_content(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('updated')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('hello world')\n",
            "approval": True,
        }
    )

    assert "stale" in result.lower()
    assert target.read_text(encoding="utf-8") == "print('updated')\n"


def test_apply_patch_rejects_path_traversal(tmp_path):
    target = tmp_path / "safe.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "../outside.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('bad')\n",
            "approval": True,
        }
    )

    assert result.startswith("Error:")
    assert "path traversal" in result.lower()
    assert target.read_text(encoding="utf-8") == "print('hello')\n"


def test_apply_patch_rejects_sensitive_files(tmp_path):
    target = tmp_path / ".env"
    target.write_text("SECRET=1\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": ".env",
            "expected_original_content": "SECRET=1\n",
            "proposed_content": "SECRET=2\n",
            "approval": True,
        }
    )

    assert result.startswith("Error:")
    assert "sensitive" in result.lower()
    assert target.read_text(encoding="utf-8") == "SECRET=1\n"


def test_apply_patch_handles_unchanged_content(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("print('hello')\n", encoding="utf-8")

    result = apply_patch.invoke(
        {
            "repository_path": str(tmp_path),
            "file_path": "sample.py",
            "expected_original_content": "print('hello')\n",
            "proposed_content": "print('hello')\n",
            "approval": True,
        }
    )

    assert "No changes applied" in result
    assert target.read_text(encoding="utf-8") == "print('hello')\n"


def test_analyze_repository_handles_unparseable_structured_findings(
    tmp_path,
    monkeypatch,
):
    (tmp_path / "main.py").write_text("print('hello')\n", encoding="utf-8")

    def mock_git_run(command, **kwargs):
        stdout = "main\n" if command[1] == "branch" else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.tools.subprocess.run", mock_git_run)
    monkeypatch.setattr(
        "app.tools.analyze_python_files.func",
        lambda **kwargs: "Python syntax scan passed: 1 file checked.\nStructured findings (JSON):\nnot json",
    )

    result = analyze_repository.invoke(
        {"repository_path": str(tmp_path)}
    )

    assert "Python syntax scan passed" in result
    assert "Code Quality Findings" in result
    assert "could not parse structured findings" in result.lower()