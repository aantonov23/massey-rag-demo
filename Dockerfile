FROM python:3.12-slim-bookworm AS base
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
RUN python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=".cache/bge", threads=2)'
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable --no-cache
RUN mkdir data && echo '{"sources":[]}' > data/manifest.json && \
    python -c 'from pathlib import Path; from massey_rag_demo.ingestion import rebuild; rebuild(Path("data/manifest.json"), Path("data"), Path("indexes/public.json"))' && \
    chmod 444 indexes/public.json

FROM base
COPY alembic.ini ./
COPY migrations/ migrations/
ENV HF_HUB_OFFLINE=1 HOME=/tmp
COPY --from=build /app/.venv .venv
COPY --from=build /app/.cache/bge .cache/bge
COPY --from=build /app/data data
COPY --from=build /app/indexes indexes
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3).close()"]
CMD ["uvicorn", "massey_rag_demo.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
