# Voice worker for LiveKit Cloud. Build from agents/ so shared/ is included.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN adduser --disabled-password --gecos "" --uid 10001 appuser

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY shared ./shared
COPY voice ./voice
RUN uv run --no-sync python -m voice.main download-files && chown -R appuser /app

USER appuser
ENV UV_CACHE_DIR=/tmp/uv-cache
CMD ["uv", "run", "--no-sync", "python", "-m", "voice.main", "start"]
