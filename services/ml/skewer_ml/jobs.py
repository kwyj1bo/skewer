"""Python side of Skewer's Postgres job queue.

Same protocol as apps/api/internal/queue (Go): claim one job with
FOR UPDATE SKIP LOCKED, keep the lease alive while working, then mark it
done, schedule a retry with backoff and jitter, or mark it dead. The Go
reaper re-queues jobs whose lease expired, so a crashed Python worker
loses no work. Handlers must be idempotent: delivery is at least once.
"""

from __future__ import annotations

import json
import logging
import os
import random
import signal
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import psycopg

log = logging.getLogger("skewer.jobs")


class Permanent(Exception):
    """Raise for failures that retrying cannot fix (bad input, missing player)."""


@dataclass
class Job:
    id: int
    kind: str
    payload: dict
    attempts: int
    max_attempts: int
    claim: str | None = None


Handler = Callable[[Job], None]


def check_claim(conn: psycopg.Connection, job: Job) -> None:
    """Lock the current claim until a handler's model registration commits."""
    if job.claim is None:
        return
    current = conn.execute("SELECT claim::text,status FROM jobs WHERE id=%s FOR UPDATE", (job.id,)).fetchone()
    if current != (job.claim, "running"):
        raise Permanent("training job lost its claim before registration")


def backoff_seconds(attempt: int, base: float = 2.0, cap: float = 300.0) -> float:
    """Exponential backoff with full jitter, like resilience.Backoff in Go."""
    return 2.0 + random.uniform(0, min(cap, base * 2 ** max(0, attempt - 1)))


class Runner:
    def __init__(self, dsn: str, handlers: dict[str, Handler], lease_seconds: int = 900, worker_id: str | None = None):
        self.dsn = dsn
        self.handlers = handlers
        self.lease = lease_seconds
        self.id = worker_id or f"py-{socket.gethostname()}-{os.getpid()}"
        self.stop = threading.Event()

    def claim(self, conn: psycopg.Connection) -> Job | None:
        row = conn.execute(
            """UPDATE jobs SET status = 'running', attempts = attempts + 1,
                   locked_until = now() + make_interval(secs => %s), locked_by = %s, claim=gen_random_uuid(), updated_at = now()
               WHERE id = (SELECT id FROM jobs
                           WHERE status = 'queued' AND run_after <= now() AND kind = ANY(%s)
                           ORDER BY priority, run_after, id
                           FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING id, kind, payload, attempts, max_attempts, claim::text""",
            (self.lease, self.id, list(self.handlers)),
        ).fetchone()
        conn.commit()
        if row is None:
            return None
        payload = row[2] if isinstance(row[2], dict) else json.loads(row[2])
        return Job(row[0], row[1], payload, row[3], row[4], row[5])

    def _heartbeat(self, job: Job, done: threading.Event) -> None:
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            while not done.wait(self.lease / 3):
                changed = conn.execute("""UPDATE jobs SET locked_until = now() + make_interval(secs => %s)
                                          WHERE id = %s AND status = 'running' AND claim::text=%s""",
                                       (self.lease, job.id, job.claim)).rowcount
                if changed != 1:
                    done.set()

    def execute(self, conn: psycopg.Connection, job: Job) -> str:
        done = threading.Event()
        hb = threading.Thread(target=self._heartbeat, args=(job, done), daemon=True)
        hb.start()
        t0 = time.time()
        try:
            self.handlers[job.kind](job)
            conn.execute("""UPDATE jobs SET status = 'done', locked_until = NULL, last_error = NULL, updated_at = now()
                            WHERE id = %s AND claim::text=%s AND status='running'""", (job.id, job.claim))
            outcome = "ok"
            log.info("job done", extra={"job_id": job.id, "kind": job.kind, "s": round(time.time() - t0, 1)})
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:2000]
            if isinstance(e, Permanent) or job.attempts >= job.max_attempts:
                conn.execute("""UPDATE jobs SET status = 'dead', locked_until = NULL, last_error = %s, updated_at = now()
                                WHERE id = %s AND claim::text=%s AND status='running'""", (msg, job.id, job.claim))
                outcome = "dead"
                log.exception("job dead", extra={"job_id": job.id, "kind": job.kind})
            else:
                delay = backoff_seconds(job.attempts)
                conn.execute("""UPDATE jobs SET status = 'queued', locked_until = NULL, last_error = %s,
                                run_after = now() + make_interval(secs => %s), updated_at = now()
                                WHERE id = %s AND claim::text=%s AND status='running'""",
                             (msg, delay, job.id, job.claim))
                outcome = "retry"
                log.warning("job failed, will retry in %.0fs: %s", delay, msg, extra={"job_id": job.id})
        finally:
            done.set()
            conn.commit()
        return outcome

    def run(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self.stop.set())
        log.info("ml worker started: %s handles %s", self.id, ", ".join(self.handlers))
        idle = 0.2
        while not self.stop.is_set():
            try:
                with psycopg.connect(self.dsn) as conn:
                    while not self.stop.is_set():
                        job = self.claim(conn)
                        if job is None:
                            self.stop.wait(idle)
                            idle = min(idle * 2, 2.0)
                            continue
                        idle = 0.2
                        self.execute(conn, job)
            except psycopg.OperationalError as e:
                log.warning("database unavailable, retrying: %s", e)
                self.stop.wait(2)
        log.info("ml worker stopped")
