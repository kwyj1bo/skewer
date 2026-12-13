# Chess assistant: FastAPI service, streams answers over SSE.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY skewer_assistant ./skewer_assistant
RUN useradd --system --uid 10001 skewer
USER skewer
ENV MODELS_DIR=/models
EXPOSE 8090
CMD ["/app/.venv/bin/uvicorn", "skewer_assistant.app:app", "--host", "0.0.0.0", "--port", "8090"]
