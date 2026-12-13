"""Real Postgres coverage for model scope, progress, retry, and snapshot eligibility."""

import copy
import hashlib
import json
from datetime import UTC, datetime, timedelta

import chess
import psycopg
import pytest
from test_calibration_fit import Evaluator, samples

from skewer_ml.calibrate import enqueue_calibration, handle_calibrate
from skewer_ml.calibration_data import game_bucket, load_samples
from skewer_ml.jobs import Job, Permanent, Runner


@pytest.fixture
def models(dsn):
    blob = b"test-model"
    sha = hashlib.sha256(blob).hexdigest()
    with psycopg.connect(dsn) as conn:
        players = [conn.execute("INSERT INTO players(platform,username,username_key) VALUES('upload',%s,%s) RETURNING id",
                                (name, name)).fetchone()[0] for name in ("target", "other")]
        ids = []
        for player, tc in ((players[0], "blitz"), (players[0], "rapid"), (players[1], "blitz")):
            ids.append(conn.execute(
                """INSERT INTO bot_models(player_id,base_model,personal,games,positions,temperature,onnx,sha256,metrics,time_class)
                   VALUES(%s,'base-test',true,100,3000,1,%s,%s,'{"keep":"value"}',%s) RETURNING id""",
                (player, blob, sha, tc),
            ).fetchone()[0])
    return players, ids


def artifact(dsn, model_id):
    with psycopg.connect(dsn) as conn:
        return conn.execute("SELECT metrics->'calibration' FROM bot_models WHERE id=%s", (model_id,)).fetchone()[0]


def handler(dsn, evaluator):
    return handle_calibrate(dsn, evaluator_factory=lambda blob: evaluator, sample_loader=lambda *args: (samples(0), samples(1)))


def job(models):
    players, ids = models
    return Job(1, "ml.calibrate", {"playerId": players[0], "modelId": ids[0], "timeClass": "blitz"}, 1, 3)


def test_exact_model_scope_and_idempotency(dsn, models):
    evaluator = Evaluator()
    execute = handler(dsn, evaluator)
    execute(job(models))
    first = artifact(dsn, models[1][0])
    assert first["status"] == "ready"
    assert first["modelId"] == models[1][0] and first["playerId"] == models[0][0]
    assert first["timeClass"] == "blitz"
    assert len(evaluator.seen) == 48
    execute(job(models))
    assert len(evaluator.seen) == 48
    assert artifact(dsn, models[1][0]) == first
    assert artifact(dsn, models[1][1]) is None and artifact(dsn, models[1][2]) is None
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT metrics->>'keep' FROM bot_models WHERE id=%s", (models[1][0],)).fetchone()[0] == "value"


@pytest.mark.parametrize("field,value", [("modelId", 99999), ("playerId", 99999), ("timeClass", "rapid"),
                                          ("playerId", "1"), ("timeClass", None), ("modelId", True)])
def test_rejects_model_player_and_time_class_mismatches(dsn, models, field, value):
    requested = job(models)
    requested.payload[field] = value
    with pytest.raises(Permanent):
        handler(dsn, Evaluator())(requested)
    assert artifact(dsn, models[1][0]) is None


@pytest.mark.parametrize("field,value", [("modelId", 999), ("playerId", 999), ("timeClass", "rapid"),
                                          ("engine.rootNodes", 12_000), ("engine.hashMb", 32),
                                          ("engine.name", "Other engine"), ("parameters.penalty", -1),
                                          ("parameters.penalty", "1"), ("phases", {"opening": {"penalty": 100}}),
                                          ("test.meanLossCi95", [-100, 100]), ("test.moveMatch", 1.1),
                                          ("temperature", 0.5), ("policy.mateDistanceAffectsLoss", True)])
def test_incompatible_completed_artifact_is_recomputed(dsn, models, field, value):
    evaluator = Evaluator()
    execute = handler(dsn, evaluator)
    execute(job(models))
    previous = copy.deepcopy(artifact(dsn, models[1][0]))
    expected_penalty = previous["parameters"]["penalty"]
    if "." in field:
        section, name = field.split(".")
        previous[section][name] = value
    else:
        previous[field] = value
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE bot_models SET metrics=jsonb_set(metrics,'{calibration}',%s::jsonb) WHERE id=%s",
                     (json.dumps(previous), models[1][0]))
    execute(job(models))
    assert len(evaluator.seen) == 96
    assert artifact(dsn, models[1][0])["parameters"]["penalty"] == pytest.approx(expected_penalty)


def test_insufficient_does_not_start_engine(dsn, models):
    def forbidden(blob):
        raise AssertionError("engine must not start")

    execute = handle_calibrate(dsn, evaluator_factory=forbidden, sample_loader=lambda *args: ([], []))
    execute(job(models))
    execute(job(models))
    assert artifact(dsn, models[1][0])["status"] == "insufficient"


def test_engine_error_keeps_running_status_and_runner_retries(dsn, models):
    class Broken(Evaluator):
        def evaluate(self, sample):
            raise RuntimeError("engine watchdog expired")

    execute = handler(dsn, Broken())
    with psycopg.connect(dsn) as conn:
        enqueue_calibration(conn, models[0][0], models[1][0], "blitz")
        conn.commit()
        runner = Runner(dsn, {"ml.calibrate": execute}, lease_seconds=30)
        claimed = runner.claim(conn)
        assert runner.execute(conn, claimed) == "retry"
        state = conn.execute("SELECT status,last_error FROM jobs WHERE id=%s", (claimed.id,)).fetchone()
        assert state[0] == "queued" and "watchdog" in state[1]
    stored = artifact(dsn, models[1][0])
    assert stored["status"] == "running" and "completedAt" not in stored


def test_live_dedupe_key_matches_api_and_is_transactional(dsn, models):
    with psycopg.connect(dsn) as conn:
        for _ in range(2):
            enqueue_calibration(conn, models[0][0], models[1][0], "blitz")
        rows = conn.execute("SELECT kind,payload,dedupe_key FROM jobs").fetchall()
        assert rows == [("ml.calibrate", job(models).payload, f"ml.calibrate:{models[1][0]}:v1")]
        conn.rollback()
        assert not conn.execute("SELECT id FROM jobs").fetchall()


def test_bad_sha_cannot_be_calibrated(dsn, models):
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE bot_models SET sha256='wrong' WHERE id=%s", (models[1][0],))
    with pytest.raises(ValueError, match="ONNX bytes"):
        handler(dsn, Evaluator())(job(models))
    assert artifact(dsn, models[1][0]) is None


def test_sample_query_enforces_player_tc_clock_snapshot_and_replay(dsn, models):
    players, _ = models
    snapshot = datetime.now(UTC)
    before, after = snapshot - timedelta(days=1), snapshot + timedelta(days=1)
    # Every eligible game contributes one phase, including unknown clocks.
    specifications = [(players[0], "blitz", None, before, before), (players[0], "blitz", 2000, before, before),
                      (players[0], "blitz", 1999, before, before), (players[1], "blitz", 3000, before, before),
                      (players[0], "rapid", 3000, before, before), (players[0], "blitz", 3000, after, before),
                      (players[0], "blitz", 3000, before, after)]
    expected = []
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO positions(hash,fen) VALUES(1,%s)", (chess.STARTING_FEN,))
        for index, (player, tc, clock, created, played) in enumerate(specifications):
            game_id = next(game for game in range(index * 100 + 1, index * 100 + 100) if game_bucket(game) < 2)
            conn.execute(
                """INSERT INTO games(id,platform,external_id,rated,time_class,played_at,created_at,white_id,black_id,
                                     result,eco,opening,plies,moves_san)
                   VALUES(%s,'upload',%s,true,%s,%s,%s,%s,%s,'1-0','','',1,'e4')""",
                (game_id, str(index), tc, played, created, player, players[1]),
            )
            conn.execute(
                """INSERT INTO game_moves(game_id,ply,hash_before,hash_after,move_uci,move_san,white_moved,mover_id,clock_cs,phase)
                   VALUES(%s,1,1,2,'e2e4','e4',true,%s,%s,'opening')""", (game_id, player, clock),
            )
            if index < 2:
                expected.append(game_id)
        validation, test = load_samples(conn, players[0], "blitz", snapshot)
        assert sorted(sample.game_id for sample in validation + test) == expected
        all_classes = load_samples(conn, players[0], "all", snapshot)
        assert len(all_classes[0] + all_classes[1]) == 3
