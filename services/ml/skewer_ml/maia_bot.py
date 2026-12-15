"""Queued Maia personalization. Checkpoints stay outside Git; ONNX uses the existing model store."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import psycopg

from .human_data import load_games
from .human_policy import UPSTREAM_REVISION, MaiaPolicy
from .jobs import Permanent, check_claim
from .maia_experiment import personalize
from .maia_foundation import FOUNDATIONS
from .maia_training import TrainingConfig


def handle_maia_bot(dsn: str):
    def handler(job):
        player_id = job.payload.get("playerId")
        time_class = job.payload.get("timeClass", "all")
        if type(player_id) is not int or player_id <= 0:
            raise Permanent("invalid playerId")
        model_name = os.environ.get("MAIA3_MODEL", "maia3-5m")
        if model_name not in FOUNDATIONS:
            raise Permanent("unknown MAIA3_MODEL")
        foundation = FOUNDATIONS[model_name]
        checkpoint = os.environ.get("MAIA3_CHECKPOINT", "")
        if not checkpoint or not Path(checkpoint).is_file():
            raise Permanent("MAIA3_CHECKPOINT must point to an official, locally provisioned checkpoint")
        try:
            foundation.verify(Path(checkpoint))
        except ValueError as exc:
            raise Permanent(str(exc)) from exc
        config = TrainingConfig(strategy=os.environ.get("MAIA3_STRATEGY", "last2"),
                                epochs=int(os.environ.get("MAIA3_EPOCHS", "6")))
        config.validate()
        deadline = time.monotonic() + int(os.environ.get("MAIA3_JOB_TIMEOUT_SECONDS", "1800"))
        with psycopg.connect(dsn) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            if conn.execute("SELECT EXISTS(SELECT 1 FROM bot_models WHERE training_job_id=%s)", (job.id,)).fetchone()[0]:
                return
            coverage = fetch_coverage(conn, job)
            games = load_games(conn, player_id, time_class)
            conn.commit()
        with psycopg.connect(dsn, autocommit=True) as progress_conn:
            last = 0.0

            def progress(value):
                nonlocal last
                if time.monotonic() >= deadline:
                    raise Permanent("Maia-3 training exceeded its time budget")
                if time.monotonic() - last < 2 and value["stage"] == "training":
                    return
                last = time.monotonic()
                changed = progress_conn.execute(
                    """UPDATE jobs SET payload=jsonb_set(payload,'{progress}',%s::jsonb)
                       WHERE id=%s AND status='running' AND (%s::text IS NULL OR claim::text=%s)""",
                    (json.dumps(value), job.id, job.claim, job.claim),
                ).rowcount
                if job.claim is not None and changed != 1:
                    raise Permanent("training job lost its claim")

            progress({"stage": "loading", "completed": 0, "total": 1})
            policy = MaiaPolicy(checkpoint, model=model_name)
            with tempfile.TemporaryDirectory() as tmp:
                metrics = personalize(policy, games, Path(tmp), config, progress)
                blob = (Path(tmp) / "personal.onnx").read_bytes()
                history_path = Path(tmp) / "history.json"
                history_artifact = history_path.read_text() if history_path.exists() else None
            metrics.update({"timeClass": time_class, "historyScope": "full_public" if job.payload.get("fullHistory") else "recent",
                            "coverage": coverage, "dataset_limited": False,
                            "source": {"codeRevision": UPSTREAM_REVISION, "weightRevision": foundation.revision,
                                       "checkpointSha256": hashlib.sha256(Path(checkpoint).read_bytes()).hexdigest()}})
            with psycopg.connect(dsn) as conn:
                check_claim(conn, job)
                conn.execute(
                    """INSERT INTO bot_models(player_id,base_model,personal,games,positions,temperature,onnx,sha256,
                                              metrics,time_class,training_job_id,historical_policy)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT(training_job_id) DO NOTHING""",
                    (player_id, model_name, metrics["personal"], metrics["games"], metrics["loaded_positions"], metrics["temperature"],
                     blob, hashlib.sha256(blob).hexdigest(), json.dumps(metrics, allow_nan=False), time_class, job.id, history_artifact),
                )
                conn.commit()
            progress({"stage": "ready", "completed": 1, "total": 1})
    return handler


def fetch_coverage(conn, job) -> dict | None:
    fetch_id = job.payload.get("fetchJobId")
    if fetch_id is None:
        if job.payload.get("fullHistory"):
            raise Permanent("full history training requires completed fetch coverage")
        return None
    coverage = conn.execute(
        """SELECT complete,fetched_games,new_games,full_history FROM bot_fetch_runs
           WHERE job_id=%s AND player_id=%s AND time_class=%s""",
        (fetch_id, job.payload["playerId"], job.payload.get("timeClass", "all")),
    ).fetchone()
    if coverage is None or not coverage[0] or coverage[3] != job.payload.get("fullHistory", False):
        raise Permanent("fetch coverage is missing or incomplete")
    return {"complete": coverage[0], "fetchedGames": coverage[1], "newGames": coverage[2]}
