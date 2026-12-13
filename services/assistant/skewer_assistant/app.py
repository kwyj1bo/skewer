"""HTTP API of the assistant. The page streams each turn over SSE:
route -> tool_call/tool_result ... -> answer.

    uv run uvicorn skewer_assistant.app:app --host 127.0.0.1 --port 8090
"""

from __future__ import annotations

import logging
import os
import re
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
from .llm import AnthropicLLM, from_env
from .prep import PrepService
from .store import MemoryThreads, PgPreps, PgThreads, Threads
from .tools import Context, Toolbox

log = logging.getLogger("skewer.assistant")


class ContextIn(BaseModel):
    fen: str = Field(default="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", max_length=120)
    previousFen: str | None = Field(default=None, max_length=120)
    lastMove: str | None = Field(default=None, max_length=10)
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


class PrepIn(BaseModel):
    scoutId: str
    myColor: str = Field(pattern="^(white|black)$")
    opponent: str = Field(default="Opponent", max_length=60)


class ApproveIn(BaseModel):
    keep: list[str] = Field(max_length=10)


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
        models = HumanModels(os.environ.get("MODELS_DIR", "../../apps/web/public/models"))
        state["assistant"] = assistant or Assistant(from_env(), Toolbox(os.environ.get("SKEWER_API_URL", "http://127.0.0.1:8088"), models, dsn=dsn))
        state["models"] = models
        state["locks"] = defaultdict(threading.Lock)
        state["bucket"] = Bucket(rate=float(os.environ.get("ASSISTANT_RPM", "20")), burst=5)
        a = state["assistant"]
        threads_store = state["threads"]
        state["prep"] = PrepService(a.llm, a.toolbox, store=PgPreps(threads_store.pool) if isinstance(threads_store, PgThreads) else None)
        log.info("assistant ready", extra={"llm": state["assistant"].llm.name})
        yield

    app = FastAPI(title="Skewer assistant", lifespan=lifespan)

    @app.get("/assistant/healthz")
    def health():
        return {"status": "ok", "llm": state["assistant"].llm.name, "fake": state["assistant"].llm.name == "fake",
                "humanBands": state["models"].available() if "models" in state else []}

    @app.post("/assistant/threads")
    def new_thread(body: NewThreadIn):
        return {"id": state["threads"].create(body.scoutId)}

    @app.post("/assistant/threads/{thread_id}/ask")
    def ask(thread_id: str, body: AskIn, request: Request):
        client = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
        if not state["bucket"].allow(client):
            raise HTTPException(429, "Too many questions. Wait a moment.")
        keys = request.headers.getlist("x-assistant-api-key")
        api_key = keys[0] if keys else None
        if keys and (len(keys) != 1 or not re.fullmatch(r"sk-ant-[A-Za-z0-9_-]{16,249}", api_key)):
            raise HTTPException(400, "Invalid x-assistant-api-key header.")
        models = request.headers.getlist("x-assistant-model")
        requested_model = models[0] if models else os.environ.get("SKEWER_LLM_MODEL", "claude-opus-5-5")
        allowed_models = {os.environ.get("SKEWER_LLM_MODEL", "claude-opus-5-5"),
                          "claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5"}
        if models and (len(models) != 1 or requested_model not in allowed_models or api_key is None):
            raise HTTPException(400, "Invalid x-assistant-model header; supply an allowed model with a key.")
        history = state["threads"].load(thread_id)
        if history is None:
            raise HTTPException(404, "Unknown conversation.")
        try:
            facts.parse(body.context.fen)
            c = body.context
            if (c.previousFen is None) != (c.lastMove is None):
                raise ValueError("previousFen and lastMove must be supplied together.")
            if c.previousFen is not None:
                played = facts.play_line(c.previousFen, [c.lastMove])
                if not played["ok"] or played["fen"] != facts.parse(c.fen).fen():
                    raise ValueError("lastMove from previousFen must produce fen.")
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        c = body.context
        ctx = Context(fen=c.fen, scout_id=c.scoutId, player_id=c.playerId, username=c.username, time_class=c.timeClass, rating=c.rating,
                      previous_fen=c.previousFen, last_move=c.lastMove)
        lock = state["locks"][thread_id]
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "Still answering the previous question.")

        def run():
            model, usage = "", {}
            request_llm = None
            try:
                active = state["assistant"]
                if api_key is not None:
                    request_llm = AnthropicLLM(model=requested_model, api_key=api_key)
                    active = Assistant(request_llm, active.toolbox)
                for ev in active.ask(body.question, ctx, history):
                    if ev.type == "answer":
                        model, usage = ev.data.get("model", ""), ev.data.get("usage", {})
                    yield ev.sse()
                state["threads"].save(thread_id, history, model, usage)
            except Exception:  # noqa: BLE001 - Never expose provider exceptions containing secrets.
                log.error("assistant turn failed")
                yield Event("error", {"message": "Something went wrong. Try again."}).sse()
            finally:
                lock.release()
                if request_llm is not None:
                    try:
                        request_llm.close()
                    except Exception:  # noqa: BLE001 - Never expose provider exceptions containing secrets.
                        log.error("assistant client cleanup failed")

        return EventSourceResponse(iterate_in_threadpool(run()), headers={"Cache-Control": "no-cache, no-transform"})

    @app.post("/assistant/prep")
    def new_prep(body: PrepIn, request: Request):
        """Step 1: a plan from the report (no model call). The user approves it before anything is written."""
        _limit(request)
        try:
            p = state["prep"].create(body.scoutId, body.myColor, body.opponent)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return p.to_dict()

    @app.get("/assistant/prep/{prep_id}")
    def get_prep(prep_id: str):
        p = state["prep"].get(prep_id)
        if p is None:
            raise HTTPException(404, "Unknown plan.")
        return p.to_dict()

    @app.post("/assistant/prep/{prep_id}/approve")
    def approve_prep(prep_id: str, body: ApproveIn, request: Request):
        """Step 2: the approved sections are written in parallel; returns the finished document."""
        _limit(request)
        try:
            p = state["prep"].approve(prep_id, body.keep)
        except KeyError as e:
            raise HTTPException(404, "Unknown plan.") from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e
        return p.to_dict()

    def _limit(request: Request):
        client = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
        if not state["bucket"].allow(client):
            raise HTTPException(429, "Too many requests. Wait a moment.")

    return app


app = build()
