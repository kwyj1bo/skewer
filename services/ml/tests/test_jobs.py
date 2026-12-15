"""Queue protocol tests against a real Postgres (skipped without TEST_DATABASE_URL)."""

import os

import psycopg
import pytest

from skewer_ml.jobs import Job, Permanent, Runner

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")


def enqueue(conn, kind, payload="{}", max_attempts=3):
    return conn.execute("INSERT INTO jobs (kind, payload, max_attempts) VALUES (%s, %s, %s) RETURNING id", (kind, payload, max_attempts)).fetchone()[0]


def status(conn, jid):
    return conn.execute("SELECT status, attempts, last_error FROM jobs WHERE id = %s", (jid,)).fetchone()


def test_claim_success_retry_and_dead(dsn):
    calls = []

    def ok(job: Job):
        calls.append(job.payload)

    def flaky(job: Job):
        raise RuntimeError("boom")

    def bad(job: Job):
        raise Permanent("no such player")

    r = Runner(dsn, {"ml.ok": ok, "ml.flaky": flaky, "ml.bad": bad}, lease_seconds=30)
    with psycopg.connect(dsn) as conn:
        a = enqueue(conn, "ml.ok", '{"playerId": 7}')
        b = enqueue(conn, "ml.flaky", max_attempts=2)
        c = enqueue(conn, "ml.bad")
        other = enqueue(conn, "scout.fetch")  # not ours: must not be claimed
        conn.commit()
        seen = set()
        while (job := r.claim(conn)) is not None:
            seen.add(job.id)
            r.execute(conn, job)
            conn.execute("UPDATE jobs SET run_after = now() WHERE status = 'queued'")  # skip the backoff wait
            conn.commit()
        assert other not in seen
        assert calls == [{"playerId": 7}]
        assert status(conn, a)[0] == "done"
        assert status(conn, b)[:2] == ("dead", 2)  # retried once, then dead
        assert status(conn, c)[0] == "dead" and "no such player" in status(conn, c)[2]
        assert status(conn, other)[0] == "queued"


def test_replaced_claim_cannot_complete_the_new_workers_job(dsn):
    def replaced(job):
        with psycopg.connect(dsn) as other:
            other.execute("UPDATE jobs SET claim=gen_random_uuid(),locked_by='replacement' WHERE id=%s", (job.id,))

    runner = Runner(dsn, {"ml.test": replaced}, lease_seconds=30)
    with psycopg.connect(dsn) as conn:
        job_id = enqueue(conn, "ml.test")
        conn.commit()
        claimed = runner.claim(conn)
        runner.execute(conn, claimed)
        assert status(conn, job_id)[0] == "running"
        assert conn.execute("SELECT locked_by FROM jobs WHERE id=%s", (job_id,)).fetchone()[0] == "replacement"
