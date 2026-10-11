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
- Docker containerization
- CI/CD integration
- Expanded regression and safety tests
