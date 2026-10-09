import ast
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


class SyntaxFinding(TypedDict):
    category: str
    severity: str
    file: str
    line: int | None
    evidence: str
    recommendation: str
    verification_status: str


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
    syntax_findings: list[SyntaxFinding] = []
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
            ast.parse(source, filename=filename)
        except SyntaxError as error:
            location = (
                f"{filename}:{error.lineno}"
                if error.lineno is not None
                else filename
            )
            syntax_errors.append(f"{location}: {error.msg}")
            syntax_findings.append(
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

    if not syntax_errors:
        if not unreadable_files:
            return (
                f"Python syntax scan passed: {len(python_files)} accessible "
                "Python file(s) checked; no syntax errors found."
            )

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

    if syntax_findings:
        result += "\nStructured findings (JSON):\n" + json.dumps(
            syntax_findings,
            indent=2,
        )

    return result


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

    if git_result.startswith("Current branch:"):
        git_section = f"Check completed:\n{git_result}"
        git_summary = "Git status retrieved"
    else:
        git_section = f"Check could not be completed: {git_result}"
        git_summary = f"Git status: {git_result}"

    summary = [
        f"- {syntax_summary}",
        f"- {git_summary}",
        "- A passing Python syntax scan does not establish that the "
        "repository is bug-free.",
    ]

    return "\n\n".join(
        [
            f"Repository Overview\n{overview}",
            f"Python Syntax Analysis\n{syntax_section}",
            f"Git Status\n{git_section}",
            "Summary\n" + "\n".join(summary),
        ]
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
        return f"Error running Git: {error.stderr.strip()}"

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