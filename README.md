# AI Software Engineering Agent

An AI-powered agent for repository analysis, evidence-backed findings, safe patch proposals, approval-gated code changes, and post-patch verification.

## Features

- Repository discovery and overview
- Python syntax and deterministic code-quality analysis
- Structured findings with evidence and recommendations
- Git status and commit history inspection
- Unified diff generation without applying changes
- Approval-gated patch application
- Post-patch test execution and finding verification

## Technology Stack

- Python
- LangChain
- LangGraph
- OpenRouter
- pytest
- Python AST
- Git

## Setup

Create and activate a virtual environment:

    python -m venv .venv
    source .venv/bin/activate

Install dependencies according to the project's dependency configuration and configure the required OpenRouter API key locally. Never commit secrets.

## Run

    python main.py

## Docker

Build the API image from the project root with Docker or Podman:

    docker build -t ai-engineering-agent .
    podman build -t ai-engineering-agent .

Set `REPOSITORY_PATH` to the absolute path of the Git repository you want to analyze:

    REPOSITORY_PATH="$(realpath /absolute/path/to/repository)"

Run with Docker, keeping the repository read-only and matching the host UID/GID for Git:

    docker run --rm -p 127.0.0.1:8000:8000 \
      --user "$(id -u):$(id -g)" \
      --mount "type=bind,source=$REPOSITORY_PATH,target=/workspace,readonly" \
      ai-engineering-agent

On Fedora, run rootless Podman with the same UID/GID. The `z` mount option applies a shared SELinux label so the container can read the host repository:

    podman run --rm -p 127.0.0.1:8000:8000 \
      --userns=keep-id \
      --user "$(id -u):$(id -g)" \
      -v "$REPOSITORY_PATH:/workspace:ro,z" \
      ai-engineering-agent

In another terminal, check the service and submit an analysis request:

    curl http://localhost:8000/health
    curl -X POST http://localhost:8000/analyze \
      -H 'Content-Type: application/json' \
      -d '{"repository_path":"/workspace"}'

Mount only repositories you intend to analyze; do not mount secret files.

## Tests

    pytest -q

## Safety and Limitations

- Patch proposals do not modify files.
- Applying patches requires explicit approval and expected original content.
- Passing tests does not prove that the code is bug-free.
- A finding marked `not_reproduced` does not prove the issue was fixed.
- Analysis is limited to the checks implemented in the project.

## Roadmap

- Systematic agent evaluation
- FastAPI service
- CI/CD integration
- Expanded regression and safety tests
