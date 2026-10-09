from pathlib import Path


class ProjectConfig:
    def __init__(self, repository_path: str):
        self.repository_path = Path(repository_path).resolve()

        if not self.repository_path.exists():
            raise ValueError(
                f"Repository does not exist: {self.repository_path}"
            )

        if not self.repository_path.is_dir():
            raise ValueError(
                f"Repository path is not a directory: {self.repository_path}"
            )


def load_project(repository_path: str) -> ProjectConfig:
    return ProjectConfig(repository_path)