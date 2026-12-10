"""HTTP API of the assistant. The page streams each turn over SSE:
route -> tool_call/tool_result ... -> answer.

    uv run uvicorn skewer_assistant.app:app --host 127.0.0.1 --port 8090
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from starlette.concurrency import iterate_in_threadpool

from . import facts
from .agent import Assistant, Event
from .human import HumanModels
from .llm import from_env
from .store import MemoryThreads, PgThreads, Threads
from .tools import Context, Toolbox

log = logging.getLogger("skewer.assistant")


class ContextIn(BaseModel):
    fen: str = Field(default="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", max_length=120)
    scoutId: str | None = None
    playerId: int | None = None
    username: str | None = Field(default=None, max_length=60)
    timeClass: str | None = Field(default=None, max_length=20)
    rating: int | None = Field(default=None, ge=0, le=4000)


class AskIn(BaseModel):
    question: str = Field(max_length=4000)
    context: ContextIn = ContextIn()


class NewThreadIn(BaseModel):
    scoutId: str | None = None


class Bucket:
    """Token bucket per client: `rate` requests per minute, bursts up to `burst`."""

    def __init__(self, rate: float, burst: int):
        self.rate, self.burst = rate / 60.0, burst
        self.state: dict[str, tuple[float, float]] = defaultdict(lambda: (float(burst), time.monotonic()))
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self.lock:
            tokens, at = self.state[key]
            now = time.monotonic()
            tokens = min(self.burst, tokens + (now - at) * self.rate)
            if tokens < 1:
                self.state[key] = (tokens, now)
                return False
            self.state[key] = (tokens - 1, now)
            return True


def build(threads: Threads | None = None, assistant: Assistant | None = None) -> FastAPI:
    state: dict = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        dsn = os.environ.get("DATABASE_URL")
        state["threads"] = threads or (PgThreads(dsn) if dsn else MemoryThreads())
        models = HumanModels(os.environ.get("MODELS_DIR", "../frontend/public/models"))
        state["assistant"] = assistant or Assistant(from_env(), Toolbox(os.environ.get("SKEWER_API_URL", "http://127.0.0.1:8088"), models, dsn=dsn))
        state["models"] = models
        state["locks"] = defaultdict(threading.Lock)
        state["bucket"] = Bucket(rate=float(os.environ.get("ASSISTANT_RPM", "20")), burst=5)
        log.info("assistant ready", extra={"llm": state["assistant"].llm.name})
        yield

    app = FastAPI(title="Skewer assistant", lifespan=lifespan)

    @app.get("/assistant/healthz")
    def health():
        return {"status": "ok", "llm": state["assistant"].llm.name, "humanBands": state["models"].available() if "models" in state else []}

    @app.post("/assistant/threads")
    def new_thread(body: NewThreadIn):
        return {"id": state["threads"].create(body.scoutId)}

    @app.post("/assistant/threads/{thread_id}/ask")
    def ask(thread_id: str, body: AskIn, request: Request):
        client = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
        if not state["bucket"].allow(client):
            raise HTTPException(429, "Too many questions. Wait a moment.")
        history = state["threads"].load(thread_id)
        if history is None:
            raise HTTPException(404, "Unknown conversation.")
        try:
            facts.parse(body.context.fen)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        c = body.context
        ctx = Context(fen=c.fen, scout_id=c.scoutId, player_id=c.playerId, username=c.username, time_class=c.timeClass, rating=c.rating)
        lock = state["locks"][thread_id]
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "Still answering the previous question.")

        def run():
            model, usage = "", {}
            try:
                for ev in state["assistant"].ask(body.question, ctx, history):
                    if ev.type == "answer":
                        model, usage = ev.data.get("model", ""), ev.data.get("usage", {})
                    yield ev.sse()
                state["threads"].save(thread_id, history, model, usage)
            except Exception:
                log.exception("assistant turn failed")
                yield Event("error", {"message": "Something went wrong. Try again."}).sse()
            finally:
                lock.release()

        return EventSourceResponse(iterate_in_threadpool(run()), headers={"Cache-Control": "no-cache, no-transform"})

    return app


app = build()
