import importlib
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app import api


client = TestClient(api.app)


def create_client(allowed_root, demo_repository=None):
    return TestClient(api.create_app(allowed_root, demo_repository))


def test_health_returns_ok_status():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_analyze_returns_repository_report(tmp_path):
    workspace = tmp_path / "workspace"
    repository = workspace / "repository"
    repository.mkdir(parents=True)
    (repository / "example.py").write_text(
        "def add(left, right):\n    return left + right\n",
        encoding="utf-8",
    )

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(repository)},
    )

    assert response.status_code == 200
    assert "Repository Overview" in response.json()["report"]
    assert "Python Syntax Analysis" in response.json()["report"]
    assert "example.py" in response.json()["report"]


def test_analyze_bundled_demo_reports_syntax_and_quality_findings():
    project_root = Path(__file__).resolve().parents[1]
    demo_repository = project_root / "demo-repository"

    response = create_client(project_root, demo_repository).post(
        "/analyze",
        json={"repository_path": str(demo_repository)},
    )

    assert response.status_code == 200
    report = response.json()["report"]
    assert "syntax_error.py" in report
    assert "Python syntax errors detected" in report
    assert "quality_findings.py" in report
    assert "unused_import" in report


def test_production_demo_root_ignores_environment_override(monkeypatch):
    monkeypatch.setenv("DEMO_REPOSITORY_PATH", "/workspace")
    production_api = importlib.reload(api)

    class UnexpectedAnalyzer:
        def invoke(self, arguments):
            return "Unexpected repository analysis"

    monkeypatch.setattr(production_api, "analyze_repository", UnexpectedAnalyzer())
    response = TestClient(production_api.app).post(
        "/analyze",
        json={"repository_path": "/workspace/demo-sibling"},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Repository path is outside the bundled demo repository."
    }


def test_analyze_rejects_path_inside_workspace_but_outside_demo(tmp_path):
    workspace = tmp_path / "workspace"
    demo_repository = workspace / "demo-repository"
    other_repository = workspace / "other-repository"
    demo_repository.mkdir(parents=True)
    other_repository.mkdir()

    response = create_client(workspace, demo_repository).post(
        "/analyze",
        json={"repository_path": str(other_repository)},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Repository path is outside the bundled demo repository."
    }


def test_analyze_rejects_nonexistent_repository_without_echoing_path(
    tmp_path,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    missing_path = workspace / "missing-repository"

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(missing_path)},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Repository path does not exist."}
    assert str(missing_path) not in response.text


def test_analyze_rejects_path_outside_allowed_root(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside_repository = tmp_path / "outside"
    outside_repository.mkdir()

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(outside_repository)},
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Repository path is outside the allowed root."
    }


def test_analyze_rejects_traversal_outside_allowed_root(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    traversal_target = tmp_path / "tmp"
    traversal_target.mkdir()
    traversal_path = workspace / ".." / "tmp"

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(traversal_path)},
    )

    assert response.status_code == 403


def test_analyze_rejects_symlink_escape(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside_repository = tmp_path / "outside"
    outside_repository.mkdir()
    link = workspace / "outside-link"
    try:
        link.symlink_to(outside_repository, target_is_directory=True)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"Symlinks are unavailable: {error}")

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(link)},
    )

    assert response.status_code == 403


def test_analyze_rejects_non_directory_inside_allowed_root(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    file_path = workspace / "not-a-directory.txt"
    file_path.write_text("content", encoding="utf-8")

    response = create_client(workspace).post(
        "/analyze",
        json={"repository_path": str(file_path)},
    )

    assert response.status_code == 400


def test_analyze_rejects_blank_path(tmp_path):
    response = create_client(tmp_path).post(
        "/analyze",
        json={"repository_path": "   "},
    )

    assert response.status_code == 400


def test_analyze_rejects_missing_repository_path():
    response = client.post("/analyze", json={})

    assert response.status_code == 422


def test_analyze_hides_unexpected_errors(monkeypatch, tmp_path):
    class FailingAnalyzer:
        def invoke(self, arguments):
            raise RuntimeError("internal details")

    monkeypatch.setattr(api, "analyze_repository", FailingAnalyzer())

    response = create_client(tmp_path).post(
        "/analyze",
        json={"repository_path": str(tmp_path)},
    )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Repository analysis failed unexpectedly."
    }
    assert "internal details" not in response.text