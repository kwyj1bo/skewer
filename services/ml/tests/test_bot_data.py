import json

import chess
import psycopg
import pytest

from skewer_ml.bot import handle_bot
from skewer_ml.bot_data import load_player
from skewer_ml.jobs import Job


@pytest.fixture
def player(dsn):
    with psycopg.connect(dsn) as conn:
        player_id = conn.execute(
            """INSERT INTO players(platform,username,username_key) VALUES('lichess','target','target')
               RETURNING id""",
        ).fetchone()[0]
        conn.execute("INSERT INTO positions(hash,fen) VALUES(1,%s)", (chess.STARTING_FEN,))
        for index in range(5):
            tc = "rapid" if index < 4 else "blitz"
            game_id = conn.execute(
                """INSERT INTO games(platform,external_id,rated,time_class,played_at,white_id,black_id,
                                     result,eco,opening,plies,moves_san)
                   VALUES('lichess',%s,true,%s,now()+%s*interval '1 minute',%s,%s,'1-0','','',200,'e4')
                   RETURNING id""", (str(index), tc, index, player_id, player_id),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO game_moves(game_id,ply,hash_before,hash_after,move_uci,move_san,
                                          white_moved,mover_id,clock_cs,phase)
                   SELECT %s,n,1,2,'e2e4','e4',true,%s,10000,'opening' FROM generate_series(1,200) n""",
                (game_id, player_id),
            )
    return player_id


def test_dataset_limit_and_time_class_counts(dsn, player):
    with psycopg.connect(dsn) as conn:
        data = load_player(conn, player, "rapid", max_positions=600)
        assert data.available_positions == 800
        assert data.available_games == 4
        assert data.sampled_positions == len(data.pos) == 600
        assert data.games == 3
        assert data.position_limit == 600
        all_data = load_player(conn, player, "all", max_positions=None)
        assert all_data.position_limit is None
        assert len(all_data.pos) == 1000
        assert all_data.games == 5


def test_worker_persists_scope_coverage_and_is_idempotent(dsn, player, monkeypatch):
    from skewer_ml import bot

    monkeypatch.setattr(bot, "load_model", lambda _: None)
    original_load = bot.load_player

    def full_load(conn, player_id, tc, *, max_positions):
        assert max_positions is None
        return original_load(conn, player_id, tc, max_positions=max_positions)

    monkeypatch.setattr(bot, "load_player", full_load)

    def build(data, base, base_name, out):
        path = out + "/bot.onnx"
        with open(path, "wb") as output:
            output.write(b"test-model")
        return path, {"personal": True, "temperature": 1.0, "base": {"top1": 0.1}, "tuned": {"top1": 0.2}}

    monkeypatch.setattr(bot, "build_bot", build)
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """INSERT INTO bot_fetch_runs(job_id,player_id,time_class,full_history,complete,fetched_games,new_games)
               VALUES(55,%s,'rapid',true,true,4,3)""", (player,),
        )
    job = Job(56, "ml.bot", {"playerId": player, "timeClass": "rapid", "fullHistory": True, "fetchJobId": 55}, 1, 2)
    handler = handle_bot(dsn, "unused")
    handler(job)
    handler(job)
    with psycopg.connect(dsn) as conn:
        rows = conn.execute("SELECT time_class,games,positions,metrics FROM bot_models").fetchall()
    assert len(rows) == 1
    tc, games, positions, metrics = rows[0]
    assert (tc, games, positions) == ("rapid", 4, 800)
    assert metrics["timeClass"] == "rapid"
    assert metrics["historyScope"] == "full_public"
    assert metrics["coverage"] == {"complete": True, "fetchedGames": 4, "newGames": 3}
    json.dumps(metrics)


def test_new_model_auto_enqueues_calibration_once_and_rolls_back_on_queue_error(dsn, player, monkeypatch):
    from skewer_ml import bot

    monkeypatch.setattr(bot, "load_model", lambda _: None)

    def build(data, base, name, output):
        path = output + "/bot.onnx"
        with open(path, "wb") as stream:
            stream.write(b"test-model")
        return path, {"personal": True, "temperature": 1.0, "base": {"top1": 0.1}, "tuned": {"top1": 0.2}}

    monkeypatch.setattr(bot, "build_bot", build)
    execute = bot.handle_bot(dsn, "unused")
    job = Job(67, "ml.bot", {"playerId": player, "timeClass": "rapid"}, 1, 3)
    execute(job)
    execute(job)
    with psycopg.connect(dsn) as conn:
        models = conn.execute("SELECT id,sha256,metrics->'calibration' FROM bot_models").fetchall()
        queued = conn.execute("SELECT kind,payload,dedupe_key FROM jobs").fetchall()
    assert len(models) == 1
    model_id, sha, calibration = models[0]
    assert calibration["modelSha256"] == sha and calibration["status"] == "queued"
    assert queued == [("ml.calibrate", {"playerId": player, "modelId": model_id, "timeClass": "rapid"},
                       f"ml.calibrate:{model_id}:v1")]

    def fail(*args):
        raise RuntimeError("queue insert failed")

    monkeypatch.setattr(bot, "enqueue_calibration", fail)
    with pytest.raises(RuntimeError, match="queue insert failed"):
        execute(Job(68, "ml.bot", job.payload, 1, 3))
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT count(*) FROM bot_models").fetchone()[0] == 1
