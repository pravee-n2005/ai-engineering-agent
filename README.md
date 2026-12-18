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
- FastAPI service with `/health` and `/analyze` endpoints
- Docker image and GitHub Actions CI
- Deterministic evaluation benchmark for the analyzer

## Technology Stack

- Python
- LangChain
- LangGraph
- OpenRouter
- pytest
- Python AST
- Git
- FastAPI
- Docker
- GitHub Actions

## Setup

Create and activate a virtual environment:

    python -m venv .venv
    source .venv/bin/activate

Install dependencies according to the project's dependency configuration and configure the required OpenRouter API key locally. Never commit secrets.

## Run

    python main.py

## Docker and Render

The container includes only the curated `demo-repository` at
`/workspace/demo-repository`. The public API is pinned to that directory and
uses deterministic syntax and code-quality analysis; it does not make LLM
calls or require an API key.

Build the image from the project root with Docker or Podman:

    docker build -t ai-engineering-agent .
    podman build -t ai-engineering-agent .

Run the bundled demo locally with Docker or Podman:

    docker run --rm -p 127.0.0.1:8000:8000 ai-engineering-agent
    podman run --rm -p 127.0.0.1:8000:8000 ai-engineering-agent

In another terminal, check the service and submit an analysis request:

    curl http://localhost:8000/health
    curl -X POST http://localhost:8000/analyze \
      -H 'Content-Type: application/json' \
        -d '{"repository_path":"/workspace/demo-repository"}'

The production app always pins analysis to `/workspace/demo-repository`; it
does not read `DEMO_REPOSITORY_PATH` or another environment variable to change
that root. `create_app()` accepts explicit roots for isolated tests.

### Deploy on Render

Create a **Web Service** connected to this repository and use these settings:

- Runtime: **Docker**
- Branch: `master`
- Root Directory: leave blank; this repository has the `Dockerfile` at its root
- Dockerfile Path: `Dockerfile`
- Docker Build Context Directory: `.`
- Instance Type: **Free**
- Health Check Path: `/health`
- Environment variables: none required; Render supplies `PORT`

The container listens on `0.0.0.0` and uses Render's `PORT` value, defaulting
to `8000` for local runs. The production app always pins requests to the
bundled `/workspace/demo-repository`; environment variables cannot change the
analysis root. The public endpoints are `GET /health` and `POST /analyze`; submit
`{"repository_path":"/workspace/demo-repository"}` to analyze the sample.
Requests outside that repository are rejected. Render's free instance may
sleep when idle and can take a little while to respond to the first request
after waking.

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
- Expanded regression and safety tests
