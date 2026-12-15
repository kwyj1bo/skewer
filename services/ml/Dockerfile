# ML worker: trains opponent bots from the Postgres job queue (CPU only).
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends stockfish git ca-certificates && rm -rf /var/lib/apt/lists/*
ENV STOCKFISH_PATH=/usr/games/stockfish
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY skewer_ml ./skewer_ml
COPY models ./models
RUN useradd --system --uid 10001 skewer
USER skewer
ENV MODELS_DIR=/app/models TORCH_THREADS=2
CMD ["/app/.venv/bin/python", "-m", "skewer_ml.worker"]
