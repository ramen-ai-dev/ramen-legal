# Multi-stage production container for ramen legal hosted mode (Fly.io)
FROM node:24-slim AS web-builder

WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.6.10 /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_PREFERENCE=only-system \
    RAMEN_LEGAL_DATA_DIR=/data \
    PORT=8080

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY api ./api
COPY scripts ./scripts
COPY word-addin ./word-addin
COPY outlook-addin ./outlook-addin
COPY --from=web-builder /src/web/dist ./web/dist

RUN groupadd --gid 10001 ramen \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin ramen \
    && mkdir -p /data \
    && chown -R ramen:ramen /app /data \
    && chmod 0700 /data

USER ramen

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8080') + '/health', timeout=3)"]

CMD ["/app/.venv/bin/python", "-m", "api.server", "--mode", "hosted"]
