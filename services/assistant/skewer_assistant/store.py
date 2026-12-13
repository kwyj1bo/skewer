"""Conversation memory: threads in Postgres, or in memory for tests."""

from __future__ import annotations

import json
import threading
import uuid
from typing import Protocol

import psycopg
from psycopg_pool import ConnectionPool


class Threads(Protocol):
    def create(self, scout_id: str | None) -> str: ...
    def load(self, thread_id: str) -> list[dict] | None: ...
    def save(self, thread_id: str, messages: list[dict], model: str, usage: dict) -> None: ...


class MemoryThreads:
    def __init__(self):
        self._data: dict[str, list[dict]] = {}
        self._lock = threading.Lock()

    def create(self, scout_id: str | None) -> str:
        tid = str(uuid.uuid4())
        with self._lock:
            self._data[tid] = []
        return tid

    def load(self, thread_id: str) -> list[dict] | None:
        with self._lock:
            m = self._data.get(thread_id)
            return json.loads(json.dumps(m)) if m is not None else None

    def save(self, thread_id: str, messages: list[dict], model: str, usage: dict) -> None:
        with self._lock:
            self._data[thread_id] = json.loads(json.dumps(messages))


class PgThreads:
    def __init__(self, dsn: str):
        self.pool = ConnectionPool(dsn, min_size=1, max_size=4, open=True)

    def create(self, scout_id: str | None) -> str:
        with self.pool.connection() as c:
            return str(c.execute("INSERT INTO assistant_threads (scout_id) VALUES (%s) RETURNING id", (scout_id,)).fetchone()[0])

    def load(self, thread_id: str) -> list[dict] | None:
        try:
            uuid.UUID(thread_id)
        except ValueError:
            return None
        with self.pool.connection() as c:
            row = c.execute("SELECT messages FROM assistant_threads WHERE id = %s", (thread_id,)).fetchone()
        return row[0] if row else None

    def save(self, thread_id: str, messages: list[dict], model: str, usage: dict) -> None:
        turns = sum(1 for m in messages if m["role"] == "user" and isinstance(m["content"], list)
                    and any(b.get("text", "").startswith("<context>") for b in m["content"] if b.get("type") == "text"))
        with self.pool.connection() as c:
            c.execute(
                """UPDATE assistant_threads SET messages = %s, turns = %s, model = %s, updated_at = now(),
                     usage = (SELECT jsonb_object_agg(k, coalesce((usage->>k)::bigint, 0) + v::bigint)
                              FROM jsonb_each_text(%s::jsonb) AS t(k, v))
                   WHERE id = %s""",
                (psycopg.types.json.Jsonb(messages), turns, model, json.dumps(usage or {"input": 0}), thread_id),
            )


class PgPreps:
    """Prep plans and documents; the full state is one JSON body per row."""

    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    def save(self, prep: dict) -> None:
        with self.pool.connection() as c:
            c.execute(
                """INSERT INTO prep_docs (id, scout_id, status, body) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status, body = EXCLUDED.body, updated_at = now()""",
                (prep["id"], prep["scoutId"], prep["status"], psycopg.types.json.Jsonb(prep)),
            )

    def load(self, prep_id: str) -> dict | None:
        try:
            uuid.UUID(prep_id)
        except ValueError:
            return None
        with self.pool.connection() as c:
            row = c.execute("SELECT body FROM prep_docs WHERE id = %s", (prep_id,)).fetchone()
        return row[0] if row else None
