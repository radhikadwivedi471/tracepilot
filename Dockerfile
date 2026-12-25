# syntax=docker/dockerfile:1

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TRACEPILOT_HOST=0.0.0.0 \
    TRACEPILOT_PORT=8000

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 tracepilot \
    && useradd --uid 10001 --gid tracepilot --create-home --shell /usr/sbin/nologin tracepilot \
    && mkdir -p /app/data/chroma \
    && chown -R tracepilot:tracepilot /app

COPY pyproject.toml README.md ./
COPY app ./app
COPY cli ./cli
COPY runbooks ./runbooks
COPY frontend ./frontend

RUN pip install --no-cache-dir ".[dev]" \
    && chown -R tracepilot:tracepilot /app

USER tracepilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).read()" || exit 1

CMD ["tracepilot", "serve", "--host", "0.0.0.0", "--port", "8000"]
