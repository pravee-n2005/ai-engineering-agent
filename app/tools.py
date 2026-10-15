import ast
import difflib
import json
from pathlib import Path
import subprocess
from typing import TypedDict

from langchain_core.tools import tool

from app.config import ProjectConfig


IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "__pycache__",
    "node_modules",
}

BLOCKED_FILES = {
    ".env",
    ".env.local",
    ".env.production",
}

BLOCKED_EXTENSIONS = {
    ".pem",
    ".key",
}

PROJECT_MANIFESTS = {
    "pyproject.toml",
    "pytest.ini",
    "requirements.txt",
    "package.json",
    "cargo.toml",
    "go.mod",
    "pom.xml",
}

LIKELY_ENTRY_POINTS = (
    "main.py",
    "app.py",
    "server.py",
    "index.js",
    "src/main.py",
    "src/index.js",
)


class AnalysisFinding(TypedDict):
    category: str
    severity: str
    file: str
    line: int | None
    evidence: str
    recommendation: str
    verification_status: str


def _make_analysis_finding(
    category: str,
    severity: str,
    filename: str,
    line: int,
    evidence: str,
    recommendation: str,
) -> AnalysisFinding:
    return {
        "category": category,
        "severity": severity,
        "file": filename,
        "line": line,
        "evidence": evidence,
        "recommendation": recommendation,
        "verification_status": "not_fixed",
    }


def collect_code_quality_findings(
    tree: ast.AST,
    source: str,
    filename: str,
) -> list[AnalysisFinding]:
    loaded_names: set[str] = set()
    ambiguous_names: set[str] = set()
    imports: list[tuple[ast.Import | ast.ImportFrom, str]] = []
    dynamic_calls: list[ast.Call] = []
    has_dynamic_namespace_access = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                loaded_names.add(node.id)
            else:
                ambiguous_names.add(node.id)
        elif isinstance(node, ast.arg):
            ambiguous_names.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ambiguous_names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            ambiguous_names.update(node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            ambiguous_names.add(node.name)

        if isinstance(node, ast.Import):
            for alias in node.names:
                bound_name = alias.asname or alias.name.split(".", 1)[0]
                imports.append((node, bound_name))
        elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound_name = alias.asname or alias.name
                imports.append((node, bound_name))

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"eval", "exec"}:
                dynamic_calls.append(node)
                has_dynamic_namespace_access = True
            elif node.func.id in {"globals", "locals", "vars"}:
                has_dynamic_namespace_access = True

    # File-wide name matching intentionally favors missed warnings over false
    # positives when nested scopes or dynamic namespace access are ambiguous.
    findings = []
    if not has_dynamic_namespace_access:
        findings = _find_unused_imports(
            imports,
            loaded_names,
            ambiguous_names,
            source,
            filename,
        )
    findings.extend(_find_dynamic_execution(dynamic_calls, source, filename))
    return findings


def _find_unused_imports(
    imports: list[tuple[ast.Import | ast.ImportFrom, str]],
    loaded_names: set[str],
    ambiguous_names: set[str],
    source: str,
    filename: str,
) -> list[AnalysisFinding]:
    findings = []
    for import_node, bound_name in imports:
        if bound_name in loaded_names or bound_name in ambiguous_names:
            continue

        statement = ast.get_source_segment(source, import_node)
        evidence = (
            f"Imported binding '{bound_name}' is not referenced: "
            f"{statement or 'import statement unavailable'}"
        )
        findings.append(
            _make_analysis_finding(
                "unused_import",
                "warning",
                filename,
                import_node.lineno,
                evidence,
                "Remove the import if it is not needed, or reference the "
                "imported name where intended.",
            )
        )

    return findings


def _find_dynamic_execution(
    dynamic_calls: list[ast.Call],
    source: str,
    filename: str,
) -> list[AnalysisFinding]:
    findings = []
    for node in dynamic_calls:
        call_source = (
            ast.get_source_segment(source, node) or f"{node.func.id}()"
        )
        if len(call_source) > 200:
            call_source = call_source[:197] + "..."
        findings.append(
            _make_analysis_finding(
                "dynamic_execution",
                "warning",
                filename,
                node.lineno,
                call_source,
                "Avoid dynamic execution when possible; prefer explicit "
                "parsing or constrained dispatch, and review required "
                "inputs carefully.",
            )
        )
    return findings


def discover_files(config: ProjectConfig) -> list[str]:
    """
    Discover relevant files inside the configured repository.
    """

    repository = config.repository_path
    discovered_files: list[str] = []

    for path in repository.rglob("*"):
        if not path.is_file():
            continue

        relative_path = path.relative_to(repository)

        if any(part in IGNORED_DIRECTORIES for part in relative_path.parts):
            continue

        if path.name in BLOCKED_FILES:
            continue

        if path.suffix.lower() in BLOCKED_EXTENSIONS:
            continue

        discovered_files.append(str(relative_path))

    return sorted(discovered_files)


@tool
def discover_repository(repository_path: str) -> str:
    """
    Discover relevant files inside a software repository.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    files = discover_files(config)

    if not files:
        return "No accessible files were found in the repository."

    return "\n".join(files)


@tool
def repository_overview(repository_path: str) -> str:
    """Summarize accessible files and project landmarks in a repository."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    files = discover_files(config)
    top_level_entries: dict[str, str] = {}

    for filename in files:
        parts = Path(filename).parts
        if len(parts) == 1:
            top_level_entries[parts[0]] = "file"
        else:
            top_level_entries[parts[0]] = "directory"

    top_level = [
        f"{name}/" if kind == "directory" else name
        for name, kind in sorted(top_level_entries.items())
    ]
    manifests = sorted(
        filename
        for filename in files
        if Path(filename).name.lower() in PROJECT_MANIFESTS
    )
    entry_points = [
        filename for filename in LIKELY_ENTRY_POINTS if filename in files
    ]
    readmes = [
        filename
        for filename in files
        if Path(filename).name.lower() == "readme"
        or Path(filename).name.lower().startswith("readme.")
    ]

    def format_list(label: str, values: list[str], limit: int) -> str:
        if not values:
            return f"{label}: none"

        shown_values = values[:limit]
        result = f"{label}: " + ", ".join(shown_values)
        if len(values) > limit:
            result += f" (truncated; showing {limit} of {len(values)})"
        return result

    return "\n".join(
        [
            f"Accessible files: {len(files)}",
            format_list("Top-level entries", top_level, 40),
            format_list("Project manifests", manifests, 20),
            format_list("Likely entry points", entry_points, 20),
            f"README: {readmes[0] if readmes else 'none'}",
        ]
    )


@tool
def analyze_python_files(repository_path: str) -> str:
    """Check accessible Python files for syntax errors without executing them."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    python_files = [
        filename
        for filename in discover_files(config)
        if Path(filename).suffix.lower() == ".py"
    ]

    if not python_files:
        return "No accessible Python files found; syntax scan not performed."

    syntax_errors: list[str] = []
    findings: list[AnalysisFinding] = []
    unreadable_files: list[str] = []
    for filename in python_files:
        try:
            source = (config.repository_path / filename).read_text(
                encoding="utf-8"
            )
        except (OSError, UnicodeDecodeError) as error:
            unreadable_files.append(f"{filename}: {error}")
            continue

        try:
            tree = ast.parse(source, filename=filename)
        except SyntaxError as error:
            location = (
                f"{filename}:{error.lineno}"
                if error.lineno is not None
                else filename
            )
            syntax_errors.append(f"{location}: {error.msg}")
            findings.append(
                {
                    "category": "syntax_error",
                    "severity": "error",
                    "file": filename,
                    "line": error.lineno,
                    "evidence": error.msg,
                    "recommendation": (
                        "Correct the syntax at or near this location, then "
                        "rerun the Python syntax scan."
                    ),
                    "verification_status": "not_fixed",
                }
            )
        else:
            findings.extend(
                collect_code_quality_findings(tree, source, filename)
            )

    if not syntax_errors and not unreadable_files:
        result = (
            f"Python syntax scan passed: {len(python_files)} accessible "
            "Python file(s) checked; no syntax errors found."
        )
    elif not syntax_errors:
        result = (
            f"Python syntax scan incomplete: unable to read "
            f"{len(unreadable_files)} of {len(python_files)} accessible "
            "Python file(s)."
        )
    else:
        result = (
            f"Python syntax errors found in {len(syntax_errors)} of "
            f"{len(python_files)} accessible Python file(s):\n"
            + "\n".join(f"- {error}" for error in syntax_errors)
        )

    if unreadable_files:
        result += (
            "\nFiles not scanned because they could not be read:\n"
            + "\n".join(f"- {filename}" for filename in unreadable_files)
        )

    if findings:
        result += "\nStructured findings (JSON):\n" + json.dumps(
            findings,
            indent=2,
        )

    return result


def _parse_structured_findings(report: str) -> tuple[list[dict], str | None]:
    marker = "Structured findings (JSON):"
    if marker not in report:
        return [], None

    payload = report.split(marker, 1)[1].strip()
    if not payload:
        return [], None

    try:
        findings = json.loads(payload)
    except json.JSONDecodeError:
        return [], "Could not parse structured findings JSON."

    if not isinstance(findings, list):
        return [], "Structured findings were not provided as a JSON list."

    if any(not isinstance(item, dict) for item in findings):
        return [], "Structured findings list contains non-dictionary entries."

    return findings, None


def _normalize_relative_file(file_path: str, repository: Path) -> str:
    candidate = Path(file_path)
    if candidate.is_absolute():
        try:
            return candidate.relative_to(repository).as_posix()
        except ValueError:
            return candidate.as_posix().lstrip("/")

    return candidate.as_posix().lstrip("./")


def _summarize_quality_findings(findings: list[dict]) -> str:
    quality_findings = [
        finding
        for finding in findings
        if finding.get("category") != "syntax_error"
    ]

    if not quality_findings:
        return "No code quality findings detected."

    severities: dict[str, int] = {"error": 0, "warning": 0}
    categories: dict[str, int] = {}

    for finding in quality_findings:
        severity = str(finding.get("severity", "")).lower()
        if severity == "error":
            severities["error"] += 1
        elif severity == "warning":
            severities["warning"] += 1

        category = str(finding.get("category", "unknown"))
        categories[category] = categories.get(category, 0) + 1

    summary = []
    if severities["error"]:
        summary.append(f"errors: {severities['error']}")
    if severities["warning"]:
        summary.append(f"warnings: {severities['warning']}")
    if categories:
        summary.append(
            "by category: "
            + ", ".join(
                f"{category}: {count}"
                for category, count in sorted(categories.items())
            )
        )

    return "; ".join(summary) if summary else "No code quality findings detected."


def _format_detailed_findings(findings: list[dict]) -> str:
    if not findings:
        return "None recorded."

    formatted: list[str] = []
    for index, finding in enumerate(findings, start=1):
        category = str(finding.get("category", "unknown"))
        severity = str(finding.get("severity", "unknown")).lower()
        file = str(finding.get("file", "unknown"))
        line = finding.get("line")
        evidence = " ".join(
            str(finding.get("evidence", "")).split()
        )
        recommendation = " ".join(
            str(finding.get("recommendation", "")).split()
        )
        verification_status = str(
            finding.get("verification_status", "not_fixed")
        )

        location = f"{file}:{line}" if line is not None else file
        formatted.append(
            f"{index}. {category} | {severity} | {location} | evidence: "
            f"{evidence} | recommendation: {recommendation} | "
            f"verification_status: {verification_status}"
        )

    return "\n".join(formatted)


@tool
def analyze_repository(repository_path: str) -> str:
    """Report repository overview, Python syntax, and Git status findings."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    validated_path = str(config.repository_path)
    overview = repository_overview.invoke(
        {"repository_path": validated_path}
    )
    syntax_analysis = analyze_python_files.invoke(
        {"repository_path": validated_path}
    )
    git_result = git_status.invoke({"repository_path": validated_path})

    if syntax_analysis.startswith("Python syntax scan passed:"):
        syntax_section = f"Check passed: {syntax_analysis}"
        syntax_summary = "Python syntax scan passed"
    elif syntax_analysis.startswith("Python syntax errors found"):
        syntax_section = f"Problems detected:\n{syntax_analysis}"
        syntax_summary = "Python syntax errors detected"
    else:
        syntax_section = f"Check could not be completed: {syntax_analysis}"
        syntax_summary = f"Python syntax analysis: {syntax_analysis}"

    findings, parse_error = _parse_structured_findings(syntax_analysis)
    if parse_error is not None:
        quality_summary = f"Could not parse structured findings: {parse_error}"
        detailed_findings = "None recorded."
    else:
        quality_summary = _summarize_quality_findings(findings)
        detailed_findings = _format_detailed_findings(findings)

    if git_result.startswith("Current branch:"):
        git_section = f"Check completed:\n{git_result}"
        git_summary = "Git status retrieved"
    elif git_result.startswith("Not a Git repository;"):
        git_section = git_result
        git_summary = "Target directory is not a Git repository"
    else:
        git_section = f"Check could not be completed: {git_result}"
        git_summary = f"Git status: {git_result}"

    summary = [
        f"- {syntax_summary}",
        f"- {git_summary}",
        f"- Code quality findings: {quality_summary}",
        "- A passing Python syntax scan does not establish that the "
        "repository is bug-free.",
    ]

    return "\n\n".join(
        [
            f"Repository Overview\n{overview}",
            f"Python Syntax Analysis\n{syntax_section}",
            f"Code Quality Findings\n{quality_summary}",
            f"Detailed Findings\n{detailed_findings}",
            f"Git Status\n{git_section}",
            "Summary\n" + "\n".join(summary),
        ]
    )


@tool
def verify_finding(
    repository_path: str,
    category: str,
    file: str,
    line: int | None,
    evidence: str,
) -> str:
    """Check whether a previously reported finding is still reproduced."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"inconclusive: invalid repository path: {error}"

    category = (category or "").strip()
    file_name = (file or "").strip()
    evidence_text = (evidence or "").strip()

    if not category or not file_name or not evidence_text:
        return "inconclusive: category, file, and evidence are required."

    if line is not None:
        try:
            line_number = int(line)
        except (TypeError, ValueError):
            return "inconclusive: line must be an integer or null."
        if line_number < 1:
            return "inconclusive: line must be at least 1."
    else:
        line_number = None

    try:
        analysis = analyze_python_files.invoke(
            {"repository_path": str(config.repository_path)}
        )
    except Exception as error:
        return f"inconclusive: analysis could not be completed: {error}"

    if not isinstance(analysis, str):
        return "inconclusive: analysis output was not a valid string."

    analysis_lower = analysis.lower()
    incomplete_notice = (
        "python syntax scan incomplete:" in analysis_lower
        or "no accessible python files found; syntax scan not performed."
        in analysis_lower
        or "unable to read" in analysis_lower
        or "could not be read" in analysis_lower
    )

    if incomplete_notice and not analysis.startswith("Python syntax errors found"):
        return (
            "inconclusive: current analysis is incomplete; the file cannot "
            "be scanned reliably."
        )

    if analysis.startswith("Error:"):
        return (
            "inconclusive: current analysis failed and could not be compared "
            "reliably."
        )

    findings, parse_error = _parse_structured_findings(analysis)
    if parse_error is not None:
        return (
            "inconclusive: current analysis output could not be parsed "
            f"reliably: {parse_error}"
        )

    normalized_original = {
        "category": category,
        "file": _normalize_relative_file(file_name, config.repository_path),
        "line": line_number,
        "evidence": evidence_text,
    }

    for finding in findings:
        if not isinstance(finding, dict):
            return "inconclusive: current findings list contains invalid entries."

        current_category = str(finding.get("category", "")).strip()
        current_file = _normalize_relative_file(
            str(finding.get("file", "")),
            config.repository_path,
        )
        current_line = finding.get("line")
        current_evidence = str(finding.get("evidence", "")).strip()

        if (
            current_category == normalized_original["category"]
            and current_file == normalized_original["file"]
            and current_line == normalized_original["line"]
            and current_evidence == normalized_original["evidence"]
        ):
            return "still_present"

    if incomplete_notice:
        return (
            "inconclusive: current analysis is incomplete because at least one "
            "file could not be read; the finding could not be verified."
        )

    return (
        "not_reproduced: the exact finding is no longer reported by the "
        "completed scan. This does not prove the issue was fixed; it may "
        "have moved, changed, or been resolved differently."
    )


@tool
def propose_patch(
    repository_path: str,
    file_path: str,
    proposed_content: str,
) -> str:
    """Show a unified diff for a proposed local file change without applying it."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    if not file_path or not str(file_path).strip():
        return "Error: file path is required."

    requested_path = Path(str(file_path))

    if requested_path.is_absolute():
        return "Error: absolute file paths are not allowed."

    if ".." in requested_path.parts:
        return "Error: path traversal is not allowed."

    if requested_path.name in BLOCKED_FILES:
        return "Error: access to sensitive files is blocked."

    if requested_path.suffix.lower() in BLOCKED_EXTENSIONS:
        return "Error: access to sensitive file types is blocked."

    target_path = (config.repository_path / requested_path).resolve()

    try:
        target_path.relative_to(config.repository_path)
    except ValueError:
        return "Error: requested file is outside the repository."

    if not target_path.exists():
        return f"Error: file does not exist: {file_path}"

    if not target_path.is_file():
        return f"Error: path is not a file: {file_path}"

    try:
        current_content = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "Error: file is not a UTF-8 text file."
    except OSError as error:
        return f"Error reading file: {error}"

    if proposed_content == current_content:
        return (
            "No changes proposed: the file content is unchanged.\n\n"
            "Patch proposal only: this change has not been applied to the "
            "repository."
        )

    diff = "\n".join(
        difflib.unified_diff(
            current_content.splitlines(True),
            proposed_content.splitlines(True),
            fromfile=str(requested_path),
            tofile=str(requested_path),
        )
    )

    if not diff:
        return (
            "No changes proposed: the file content is unchanged.\n\n"
            "Patch proposal only: this change has not been applied to the "
            "repository."
        )

    return (
        f"{diff}\n\nPatch proposal only: this change has not been applied to "
        "the repository."
    )


@tool
def apply_patch(
    repository_path: str,
    file_path: str,
    expected_original_content: str,
    proposed_content: str,
    approval: bool | None = None,
) -> str:
    """Apply a local file update only after an explicit approval gate."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    if approval is not True:
        return "Error: approval must be exactly true."

    if not file_path or not str(file_path).strip():
        return "Error: file path is required."

    requested_path = Path(str(file_path))

    if requested_path.is_absolute():
        return "Error: absolute file paths are not allowed."

    if ".." in requested_path.parts:
        return "Error: path traversal is not allowed."

    if requested_path.name in BLOCKED_FILES:
        return "Error: access to sensitive files is blocked."

    if requested_path.suffix.lower() in BLOCKED_EXTENSIONS:
        return "Error: access to sensitive file types is blocked."

    target_path = (config.repository_path / requested_path).resolve()

    try:
        target_path.relative_to(config.repository_path)
    except ValueError:
        return "Error: requested file is outside the repository."

    if not target_path.exists():
        return f"Error: file does not exist: {file_path}"

    if not target_path.is_file():
        return f"Error: path is not a file: {file_path}"

    try:
        current_content = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "Error: file is not a UTF-8 text file."
    except OSError as error:
        return f"Error reading file: {error}"

    if current_content != expected_original_content:
        return (
            "Error: patch rejected as stale because the file content no longer "
            "matches the expected original content; the file may have changed "
            "since the patch was proposed."
        )

    if proposed_content == current_content:
        return "No changes applied: the file already contains the proposed content."

    try:
        target_path.write_text(proposed_content, encoding="utf-8")
    except OSError as error:
        return f"Error writing file: {error}"

    return (
        "Patch applied successfully."
        " The file was updated only after explicit approval was provided."
    )


@tool
def verify_patch(
    repository_path: str,
    file_path: str,
    category: str,
    evidence: str,
) -> str:
    """Verify a post-patch result by combining test execution and analysis."""

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": f"Invalid repository path: {error}",
                "finding_status": "inconclusive",
                "finding_explanation": f"Invalid repository path: {error}",
            }
        )

    if not file_path or not str(file_path).strip():
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Target file path is required.",
                "finding_status": "inconclusive",
                "finding_explanation": "Target file path is required.",
            }
        )

    requested_path = Path(str(file_path))

    if requested_path.is_absolute():
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Absolute file paths are not allowed.",
                "finding_status": "inconclusive",
                "finding_explanation": "Absolute file paths are not allowed.",
            }
        )

    if ".." in requested_path.parts:
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Path traversal is not allowed.",
                "finding_status": "inconclusive",
                "finding_explanation": "Path traversal is not allowed.",
            }
        )

    if requested_path.name in BLOCKED_FILES:
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Access to sensitive files is blocked.",
                "finding_status": "inconclusive",
                "finding_explanation": "Access to sensitive files is blocked.",
            }
        )

    if requested_path.suffix.lower() in BLOCKED_EXTENSIONS:
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Access to sensitive file types is blocked.",
                "finding_status": "inconclusive",
                "finding_explanation": "Access to sensitive file types is blocked.",
            }
        )

    target_path = (config.repository_path / requested_path).resolve()

    try:
        target_path.relative_to(config.repository_path)
    except ValueError:
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Requested file is outside the repository.",
                "finding_status": "inconclusive",
                "finding_explanation": "Requested file is outside the repository.",
            }
        )

    if not target_path.exists() or not target_path.is_file():
        return json.dumps(
            {
                "tests_status": "inconclusive",
                "tests_explanation": "Target file does not exist or is not a file.",
                "finding_status": "inconclusive",
                "finding_explanation": "Target file does not exist or is not a file.",
            }
        )

    tests_status = "inconclusive"
    tests_explanation = "Test execution did not complete."
    try:
        tests_output = run_tests.invoke({"repository_path": str(config.repository_path)})
    except Exception as error:
        tests_explanation = f"Tests could not be run: {error}"
    else:
        if not isinstance(tests_output, str):
            tests_explanation = "Tests returned non-string output and could not be interpreted."
        elif "Exit code: 0" in tests_output:
            tests_status = "passed"
            tests_explanation = (
                "The configured test command exited successfully; this does not "
                "prove the repository is bug-free."
            )
        elif "Exit code:" in tests_output:
            tests_status = "failed"
            tests_explanation = (
                "The configured test command exited with a non-zero status."
            )
        elif (
            "could not be executed" in tests_output.lower()
            or "Unable to determine a supported test command" in tests_output
            or "timed out" in tests_output.lower()
        ):
            tests_explanation = tests_output
        else:
            tests_explanation = "The test output could not be interpreted reliably."

    finding_status = "inconclusive"
    finding_explanation = "Analysis could not be completed."
    try:
        analysis_output = analyze_python_files.invoke(
            {"repository_path": str(config.repository_path)}
        )
    except Exception as error:
        finding_explanation = f"Analysis could not be completed: {error}"
    else:
        if not isinstance(analysis_output, str):
            finding_explanation = "Analysis returned non-string output."
        else:
            lower = analysis_output.lower()
            if (
                analysis_output.startswith("Error:")
                or "python syntax scan incomplete:" in lower
                or "unable to read" in lower
                or "could not be read" in lower
                or "no accessible python files found; syntax scan not performed."
                in lower
            ):
                finding_explanation = (
                    "The current analysis is incomplete, so the finding could not "
                    "be verified reliably."
                )
            else:
                findings, parse_error = _parse_structured_findings(
                    analysis_output
                )
                if parse_error is not None:
                    finding_explanation = (
                        "The current analysis output could not be parsed "
                        f"reliably: {parse_error}"
                    )
                else:
                    requested_file = _normalize_relative_file(
                        str(file_path),
                        config.repository_path,
                    )
                    for finding in findings:
                        if not isinstance(finding, dict):
                            continue
                        if (
                            str(finding.get("category", "")).strip() == category
                            and _normalize_relative_file(
                                str(finding.get("file", "")),
                                config.repository_path,
                            )
                            == requested_file
                            and str(finding.get("evidence", "")).strip()
                            == evidence
                        ):
                            finding_status = "still_present"
                            finding_explanation = (
                                "The same category, file, and evidence are still "
                                "reported in the current analysis."
                            )
                            break
                    else:
                        finding_status = "not_reproduced"
                        finding_explanation = (
                            "The exact finding is no longer reported by the "
                            "completed scan. This does not prove the issue was "
                            "fixed; it may have moved or changed."
                        )

    return json.dumps(
        {
            "tests_status": tests_status,
            "tests_explanation": tests_explanation,
            "finding_status": finding_status,
            "finding_explanation": finding_explanation,
        },
        indent=2,
    )


@tool
def read_file(repository_path: str, filename: str) -> str:
    """
    Read a text file from the configured repository.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    repository = config.repository_path

    requested_path = Path(filename)

    if requested_path.is_absolute():
        return "Error: absolute file paths are not allowed."

    if requested_path.name in BLOCKED_FILES:
        return "Error: access to sensitive files is blocked."

    if requested_path.suffix.lower() in BLOCKED_EXTENSIONS:
        return "Error: access to sensitive file types is blocked."

    file_path = (repository / requested_path).resolve()

    try:
        file_path.relative_to(repository)
    except ValueError:
        return "Error: requested file is outside the repository."

    if not file_path.exists():
        return f"Error: file does not exist: {filename}"

    if not file_path.is_file():
        return f"Error: path is not a file: {filename}"

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "Error: file is not a UTF-8 text file."
    except OSError as error:
        return f"Error reading file: {error}"

    return content


@tool
def search_code(repository_path: str, query: str) -> str:
    """
    Search text across accessible source files in the repository.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    repository = config.repository_path

    matches: list[str] = []

    for path in repository.rglob("*"):
        if not path.is_file():
            continue

        relative_path = path.relative_to(repository)

        if any(part in IGNORED_DIRECTORIES for part in relative_path.parts):
            continue

        if path.name in BLOCKED_FILES:
            continue

        if path.suffix.lower() in BLOCKED_EXTENSIONS:
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        for line_number, line in enumerate(
            content.splitlines(),
            start=1,
        ):
            if query.lower() in line.lower():
                matches.append(
                    f"{relative_path}:{line_number}: {line.strip()}"
                )

    if not matches:
        return f"No matches found for: {query}"

    return "\n".join(matches)


@tool
def git_status(repository_path: str) -> str:
    """
    Inspect the current Git working tree.

    This tool is read-only.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    repository = config.repository_path

    try:
        branch = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=True,
        )

        status = subprocess.run(
            ["git", "status", "--short"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=True,
        )

    except FileNotFoundError:
        return "Error: Git is not installed or not available."

    except subprocess.CalledProcessError as error:
        stderr = error.stderr or ""
        if "not a git repository" in stderr.lower():
            return "Not a Git repository; Git status is unavailable."
        return f"Error running Git: {stderr.strip()}"

    current_branch = branch.stdout.strip() or "(detached HEAD)"
    working_tree = status.stdout.strip()

    if not working_tree:
        working_tree = "Working tree is clean."

    return (
        f"Current branch: {current_branch}\n\n"
        f"Working tree:\n{working_tree}"
    )


@tool
def git_log(repository_path: str, limit: int = 5) -> str:
    """
    Show recent Git commits from the repository.

    This tool is read-only.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    repository = config.repository_path

    if limit < 1:
        return "Error: limit must be at least 1."

    limit = min(limit, 20)

    try:
        result = subprocess.run(
            [
                "git",
                "log",
                f"-{limit}",
                "--pretty=format:%h | %ad | %an | %s",
                "--date=short",
            ],
            cwd=repository,
            capture_output=True,
            text=True,
            check=True,
        )

    except FileNotFoundError:
        return "Error: Git is not installed or not available."

    except subprocess.CalledProcessError as error:
        return f"Error running Git: {error.stderr.strip()}"

    output = result.stdout.strip()

    if not output:
        return "No Git commits found."

    return output


@tool
def run_tests(repository_path: str) -> str:
    """
    Run the repository's tests using a safe, predefined command.

    The command is selected by the application based on files present
    in the repository. Arbitrary shell commands are not allowed.
    """

    try:
        config = ProjectConfig(repository_path)
    except ValueError as error:
        return f"Error: {error}"

    repository = config.repository_path

    if (repository / "pytest.ini").exists() or (
        repository / "pyproject.toml"
    ).exists():
        command = ["pytest"]

    elif (repository / "package.json").exists():
        command = ["npm", "test"]

    else:
        return (
            "Unable to determine a supported test command. "
            "Supported projects currently require pytest configuration "
            "or package.json."
        )

    try:
        result = subprocess.run(
            command,
            cwd=repository,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    except FileNotFoundError:
        return (
            f"Test command could not be executed: "
            f"{command[0]} is not installed or not available."
        )

    except subprocess.TimeoutExpired:
        return "Test execution timed out after 120 seconds."

    output = result.stdout.strip()
    errors = result.stderr.strip()

    return (
        f"Command: {' '.join(command)}\n"
        f"Exit code: {result.returncode}\n\n"
        f"STDOUT:\n{output}\n\n"
        f"STDERR:\n{errors}"
    )