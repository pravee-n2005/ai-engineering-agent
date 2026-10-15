from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.config import ProjectConfig
from app.tools import analyze_repository


class AnalysisRequest(BaseModel):
    repository_path: str = Field(min_length=1, strict=True)


def create_app(
    allowed_root: str | Path = "/workspace",
    demo_repository: str | Path | None = None,
) -> FastAPI:
    root = Path(allowed_root).resolve()
    demo_root = (
        Path(demo_repository).resolve()
        if demo_repository is not None
        else None
    )
    if demo_root is not None:
        try:
            demo_root.relative_to(root)
        except ValueError:
            raise ValueError("Demo repository must be inside the allowed root.") from None

    application = FastAPI()


    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}


    @application.post("/analyze")
    def analyze(request: AnalysisRequest) -> dict[str, str]:
        if not request.repository_path.strip():
            raise HTTPException(
                status_code=400,
                detail="Repository path must not be empty.",
            )

        try:
            resolved_path = Path(request.repository_path).resolve()
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(
                status_code=400,
                detail="Repository path is invalid.",
            ) from None

        try:
            resolved_path.relative_to(root)
        except ValueError:
            raise HTTPException(
                status_code=403,
                detail="Repository path is outside the allowed root.",
            ) from None

        if demo_root is not None:
            try:
                resolved_path.relative_to(demo_root)
            except ValueError:
                raise HTTPException(
                    status_code=403,
                    detail="Repository path is outside the bundled demo repository.",
                ) from None

        try:
            config = ProjectConfig(str(resolved_path))
        except ValueError:
            if resolved_path.exists():
                raise HTTPException(
                    status_code=400,
                    detail="Repository path must point to a directory.",
                ) from None
            raise HTTPException(
                status_code=404,
                detail="Repository path does not exist.",
            ) from None

        try:
            report = analyze_repository.invoke(
                {"repository_path": str(config.repository_path)}
            )
        except Exception:
            raise HTTPException(
                status_code=500,
                detail="Repository analysis failed unexpectedly.",
            ) from None

        if report.startswith("Error:"):
            raise HTTPException(
                status_code=500,
                detail="Repository analysis could not be completed.",
            )

        return {"report": report}

    return application


app = create_app(
    allowed_root="/workspace",
    demo_repository="/workspace/demo-repository",
)