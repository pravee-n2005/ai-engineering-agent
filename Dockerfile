FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0=safe.directory \
    GIT_CONFIG_VALUE_0=/workspace

WORKDIR /app

COPY requirements.txt .
RUN apt-get update \
    && apt-get install --no-install-recommends -y git \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install -r requirements.txt \
    && groupadd --system app \
    && useradd --system --gid app --home-dir /nonexistent app

COPY --chown=app:app app/__init__.py app/api.py app/config.py app/tools.py ./app/
COPY --chown=app:app demo-repository /workspace/demo-repository

USER app
EXPOSE 8000

CMD ["sh", "-c", "exec python -m uvicorn app.api:app --host 0.0.0.0 --port \"${PORT:-8000}\""]