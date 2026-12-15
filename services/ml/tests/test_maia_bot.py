import json
import os
from pathlib import Path

import psycopg
import pytest
from test_human_data import games

from skewer_ml.jobs import Job, Permanent, Runner
from skewer_ml.maia_bot import handle_maia_bot


def test_missing_checkpoint_is_an_explicit_failure(monkeypatch):
    monkeypatch.delenv("MAIA3_CHECKPOINT", raising=False)
    with pytest.raises(Permanent, match="MAIA3_CHECKPOINT"):
        handle_maia_bot("unused")(Job(1, "ml.bot", {"playerId": 1}, 1, 1))


def test_real_queued_training_registers_scoped_onnx_and_progress(dsn, monkeypatch):
    checkpoint = os.environ.get("MAIA3_CHECKPOINT")
    if not checkpoint:
        pytest.skip("set MAIA3_CHECKPOINT for queued training integration")
    monkeypatch.setenv("MAIA3_CHECKPOINT", str(Path(checkpoint).resolve()))
    monkeypatch.setenv("MAIA3_EPOCHS", "1")
    monkeypatch.setenv("MAIA3_STRATEGY", "head")
    monkeypatch.setattr("skewer_ml.maia_bot.load_games", lambda *args: games(140))
    with psycopg.connect(dsn) as conn:
        player = conn.execute("INSERT INTO players(platform,username,username_key) VALUES('lichess','target','target') RETURNING id").fetchone()[0]
        payload = {"playerId": player, "timeClass": "blitz", "modelFamily": "maia3", "fullHistory": True, "fetchJobId": 100}
        conn.execute("""INSERT INTO bot_fetch_runs(job_id,player_id,time_class,full_history,complete,fetched_games)
                        VALUES(100,%s,'blitz',true,true,140)""", (player,))
        conn.execute("INSERT INTO jobs(kind,payload) VALUES('ml.bot',%s)", (json.dumps(payload),))
        conn.commit()
        handler = handle_maia_bot(dsn)
        runner = Runner(dsn, {"ml.bot": handler})
        job = runner.claim(conn)
        assert runner.execute(conn, job) == "ok"
        model = conn.execute("SELECT base_model,time_class,metrics,onnx FROM bot_models WHERE training_job_id=%s", (job.id,)).fetchone()
        assert model[:2] == ("maia3-5m", "blitz")
        assert model[2]["historyScope"] == "full_public"
        assert model[2]["coverage"]["complete"]
        assert model[2]["test"]["deployed"]["positions"] > 0
        assert model[2]["export"]["top1Agreement"] == 1
        assert len(model[3]) > 1_000_000
        assert conn.execute("SELECT payload->'progress'->>'stage' FROM jobs WHERE id=%s", (job.id,)).fetchone()[0] == "ready"
        handler(job)
        assert conn.execute("SELECT count(*) FROM bot_models WHERE training_job_id=%s", (job.id,)).fetchone()[0] == 1
