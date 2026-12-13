"""Persist per-model quality-v1 calibration and expose the same handler to the CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from contextlib import closing

import psycopg

from .calibration_data import load_samples, sample_summary
from .calibration_fit import Calibrator, enough, finish, queued_calibration
from .calibration_policy import OnnxPolicy, StockfishEvaluator
from .jobs import Job, Permanent

TIME_CLASSES = {"all", "bullet", "blitz", "rapid", "classical", "correspondence"}


def handle_calibrate(dsn: str, *, evaluator_factory=None, sample_loader=load_samples) -> callable:
    """Update one exact model/player/time-class scope. Failures propagate to Runner."""
    factory = evaluator_factory or (lambda blob: StockfishEvaluator(OnnxPolicy(blob)))

    def handler(job: Job) -> None:
        player_id, model_id, time_class = _payload(job.payload)
        with psycopg.connect(dsn) as conn:
            locked = conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,0))",
                                  (f"ml.calibrate:{model_id}:v1",)).fetchone()[0]
            if not locked:
                raise RuntimeError("model calibration is already running")
            row = conn.execute(
                """SELECT onnx, sha256, temperature, metrics, created_at FROM bot_models
                   WHERE id=%s AND player_id=%s AND time_class=%s""", (model_id, player_id, time_class),
            ).fetchone()
            if row is None:
                raise Permanent("model not found for the requested player and timeClass")
            blob, sha, temperature, metrics, created_at = row
            blob = bytes(blob)
            if hashlib.sha256(blob).hexdigest() != sha:
                raise ValueError("modelSha256 does not match the stored ONNX bytes")
            previous = metrics.get("calibration", {})
            artifact = {**queued_calibration(sha), "status": "running", "modelId": model_id,
                        "playerId": player_id, "timeClass": time_class, "snapshotAt": created_at.isoformat(),
                        "temperature": temperature}

            def persist(value: dict) -> None:
                changed = conn.execute(
                    """UPDATE bot_models SET metrics=jsonb_set(metrics,'{calibration}',%s::jsonb,true)
                       WHERE id=%s AND player_id=%s AND time_class=%s AND sha256=%s""",
                    (json.dumps(value, allow_nan=False), model_id, player_id, time_class, sha),
                ).rowcount
                if changed != 1:
                    raise RuntimeError("calibration model scope changed during evaluation")
                conn.commit()

            persist(artifact)
            validation, test = sample_loader(conn, player_id, time_class, created_at)
            conn.commit()
            if not enough(validation) or not enough(test):
                artifact["validation"].update(sample_summary(validation))
                artifact["test"].update(sample_summary(test))
                persist(finish(artifact, "insufficient", "Each partition needs at least 24 positions from 12 games."))
                return
            with closing(factory(blob)) as evaluator:
                if _compatible(previous, artifact, evaluator.settings):
                    persist(previous)
                    return
                result = Calibrator(evaluator, temperature).run(validation, test, artifact, persist)
            persist(result)

    return handler


def enqueue_calibration(conn: psycopg.Connection, player_id: int, model_id: int, time_class: str) -> None:
    """Enqueue in the same transaction as a new model, using the queue's live-key index."""
    conn.execute(
        """INSERT INTO jobs(kind,payload,dedupe_key) VALUES('ml.calibrate',%s,%s)
           ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued','running') DO NOTHING""",
        (json.dumps({"playerId": player_id, "modelId": model_id, "timeClass": time_class}),
         f"ml.calibrate:{model_id}:v1"),
    )


def _compatible(previous: dict, current: dict, settings: dict) -> bool:
    if not isinstance(previous, dict):
        return False
    for field in ("version", "policyVersion", "modelSha256", "modelId", "playerId", "timeClass", "snapshotAt", "temperature"):
        if previous.get(field) != current[field]:
            return False
    if previous.get("policy") != current["policy"]:
        return False
    if previous.get("status") not in {"ready", "limited"}:
        return False
    engine = previous.get("engine", {})
    if not isinstance(engine, dict) or any(engine.get(key) != value for key, value in settings.items()):
        return False
    parameters, phases = previous.get("parameters"), previous.get("phases", {})
    if not isinstance(parameters, dict) or not isinstance(phases, dict):
        return False
    if any(phase not in {"opening", "middlegame", "endgame"} for phase in phases):
        return False
    for parameter in [parameters, *phases.values()]:
        penalty = parameter.get("penalty") if isinstance(parameter, dict) else None
        if type(penalty) not in (int, float) or not math.isfinite(penalty) or not 0 <= penalty <= 64:
            return False
    return bool(previous.get("completedAt")) and _valid_metrics(previous)


def _valid_metrics(artifact: dict) -> bool:
    for partition in ("validation", "test"):
        metrics = artifact.get(partition)
        if not isinstance(metrics, dict):
            return False
        positions, games = metrics.get("positions"), metrics.get("games")
        if type(positions) is not int or type(games) is not int or not 24 <= positions <= 128 or not 12 <= games <= positions:
            return False
        for name in ("humanMeanLossCp", "botMeanLossCp"):
            if not _finite_number(metrics.get(name), 0, 1000):
                return False
    test = artifact["test"]
    interval = test.get("meanLossCi95")
    if not isinstance(interval, list) or len(interval) != 2 or not all(_finite_number(value, -1000, 1000) for value in interval):
        return False
    if interval[1] < interval[0] or not _finite_number(test.get("moveMatch"), 0, 1):
        return False
    gap = test.get("gapCp")
    if not _finite_number(gap, -1000, 1000) or not math.isclose(gap, test["botMeanLossCp"] - test["humanMeanLossCp"], abs_tol=1e-6):
        return False
    halfwidth = (interval[1] - interval[0]) / 2
    return artifact["status"] != "ready" or (halfwidth <= 50 and abs(gap) <= max(15, halfwidth))


def _finite_number(value, minimum: float, maximum: float) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum


def _payload(payload: dict) -> tuple[int, int, str]:
    player_id, model_id, time_class = payload.get("playerId"), payload.get("modelId"), payload.get("timeClass")
    if (type(player_id) is not int or player_id <= 0 or type(model_id) is not int or model_id <= 0
            or not isinstance(time_class, str) or time_class not in TIME_CLASSES):
        raise Permanent("calibration requires positive integer playerId/modelId and an explicit valid timeClass")
    return player_id, model_id, time_class


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ml.calibrate handler on one stored model")
    parser.add_argument("--player-id", type=int, required=True)
    parser.add_argument("--model-id", type=int, required=True)
    parser.add_argument("--time-class", choices=sorted(TIME_CLASSES), required=True)
    args = parser.parse_args()
    payload = {"playerId": args.player_id, "modelId": args.model_id, "timeClass": args.time_class}
    dsn = os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")
    handle_calibrate(dsn)(Job(0, "ml.calibrate", payload, 1, 1))
    with psycopg.connect(dsn) as conn:
        row = conn.execute("SELECT metrics->'calibration' FROM bot_models WHERE id=%s AND player_id=%s AND time_class=%s",
                           (args.model_id, args.player_id, args.time_class)).fetchone()
        print(json.dumps(row[0], indent=2))


if __name__ == "__main__":
    main()
