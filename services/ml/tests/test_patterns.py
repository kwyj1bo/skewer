"""ml.patterns and bot data loading against a real Postgres (skipped without TEST_DATABASE_URL)."""

import hashlib
import json

import chess
import numpy as np
import psycopg
import torch

from skewer_ml.bot import load_player
from skewer_ml.model import ModelConfig, PolicyValueNet
from skewer_ml.patterns import run_patterns, summarise
from skewer_ml.puzzles import THEMES, ThemeNet


def h(fen: str) -> int:
    return int.from_bytes(hashlib.sha256(fen.encode()).digest()[:8], "little") >> 1


def norm(b: chess.Board) -> str:
    return " ".join(b.fen().split()[:4])


def seed_games(conn, n_games: int = 8) -> tuple[int, str]:
    pid = conn.execute("INSERT INTO players (platform, username, username_key) VALUES ('lichess', 'P', 'p') RETURNING id").fetchone()[0]
    opp = conn.execute("INSERT INTO players (platform, username, username_key) VALUES ('lichess', 'O', 'o') RETURNING id").fetchone()[0]
    rng = np.random.default_rng(1)
    for g in range(n_games):
        gid = conn.execute(
            """INSERT INTO games (platform, external_id, rated, time_class, played_at, white_id, black_id, result, eco, opening, plies, moves_san)
               VALUES ('lichess', %s, true, 'blitz', now(), %s, %s, '1-0', 'A00', 'x', 0, '') RETURNING id""", (f"g{g}", pid, opp)).fetchone()[0]
        b = chess.Board()
        for ply in range(1, 31):
            if b.is_game_over():
                break
            moves = list(b.legal_moves)
            mv = moves[int(rng.integers(0, len(moves)))]
            before = norm(b)
            mover = pid if b.turn == chess.WHITE else opp
            san = b.san(mv)
            b.push(mv)
            after = norm(b)
            for fen in (before, after):
                conn.execute("INSERT INTO positions (hash, fen) VALUES (%s, %s) ON CONFLICT DO NOTHING", (h(fen), fen))
            conn.execute("""INSERT INTO game_moves (game_id, ply, hash_before, hash_after, move_uci, move_san, white_moved, mover_id, phase)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'middlegame')""",
                         (gid, ply, h(before), h(after), mv.uci(), san, mover == pid, mover))
            if mover == pid and ply % 4 == 1:
                conn.execute("""INSERT INTO mistakes (game_id, ply, mover_id, hash_before, judgement, win_drop, played_uci, phase)
                                VALUES (%s, %s, %s, %s, 'blunder', 0.4, %s, 'middlegame')""", (gid, ply, pid, h(before), mv.uci()))
    sid = conn.execute("INSERT INTO scouts (player_id, time_class, max_games, status, report) VALUES (%s, 'blitz', 50, 'done', %s) RETURNING id::text",
                       (pid, json.dumps({"patterns": None}))).fetchone()[0]
    conn.commit()
    return pid, sid


def test_load_player_reads_only_their_moves(dsn):
    with psycopg.connect(dsn) as conn:
        pid, _ = seed_games(conn, 3)
        data = load_player(conn, pid)
        assert data.games == 3
        assert len(data.pos) == 45  # 15 white moves per 30-ply game
        assert set(np.unique(data.pos.wdl)) == {2}  # they won every game as White


def test_run_patterns_writes_embeddings_and_report(dsn):
    torch.manual_seed(0)
    model = ThemeNet(PolicyValueNet(ModelConfig(1, 8))).eval()
    with psycopg.connect(dsn) as conn:
        pid, sid = seed_games(conn, 8)
        summary = run_patterns(conn, model, "test", sid)
        n = conn.execute("SELECT count(*) FROM mistake_embeddings WHERE player_id = %s", (pid,)).fetchone()[0]
        assert summary["mistakes"] == n == 8 * 8  # mistakes at plies 1, 5, ..., 29
        rep = conn.execute("SELECT report FROM scouts WHERE id = %s", (sid,)).fetchone()[0]
        assert rep["patterns"]["mistakes"] == n and rep["patterns"]["model"] == "test"
        # Idempotent: running again updates rows instead of duplicating them.
        run_patterns(conn, model, "test", sid)
        assert conn.execute("SELECT count(*) FROM mistake_embeddings").fetchone()[0] == n


def test_run_patterns_reads_only_the_scouts_games(dsn):
    # A report's patterns must come from the games in its manifest, not from
    # every game of the player stored so far (another time control, say).
    torch.manual_seed(0)
    model = ThemeNet(PolicyValueNet(ModelConfig(1, 8))).eval()
    with psycopg.connect(dsn) as conn:
        pid, sid = seed_games(conn, 8)
        conn.execute("""INSERT INTO scout_games (scout_id, game_id)
                        SELECT %s, id FROM games WHERE white_id = %s ORDER BY id LIMIT 3""", (sid, pid))
        summary = run_patterns(conn, model, "test", sid)
        assert summary["mistakes"] == 3 * 8


def test_summarise_counts_themes():
    mistakes = [{"game_id": 1, "ply": i, "phase": "middlegame"} for i in range(4)]
    missed = np.zeros((4, len(THEMES)))
    missed[:3, THEMES.index("fork")] = 0.9
    allowed = np.zeros((4, len(THEMES)))
    s = summarise(mistakes, missed, allowed, np.array([0, 0, 0, -1]))
    assert s["missed"][0]["theme"] == "fork" and s["missed"][0]["count"] == 3
    assert s["headline"] == ["Most often misses forks (3 of 4 mistakes)."]
    assert s["clusters"][0]["size"] == 3 and s["clusters"][0]["themes"] == ["forks"]


def test_summarise_names_the_theme_that_stands_out():
    n = 20
    mistakes = [{"game_id": 1, "ply": i, "phase": "middlegame"} for i in range(n)]
    missed = np.zeros((n, len(THEMES)))
    missed[:8, THEMES.index("fork")] = 0.9  # common for everyone: lift 0.4 / 0.2 = 2
    missed[:4, THEMES.index("skewer")] = 0.9  # rare for others: lift 0.2 / 0.02 = 10
    allowed = np.zeros((n, len(THEMES)))
    s = summarise(mistakes, missed, allowed, np.full(n, -1), {"fork": 0.2, "skewer": 0.02})
    assert s["missed"][0]["theme"] == "fork" and s["missed"][0]["lift"] == 2.0
    assert s["headline"][-1] == "Misses skewers 10.0x as often as other players (4 of 20 mistakes)."



def test_reference_rates_need_enough_other_players(dsn):
    from skewer_ml import patterns

    torch.manual_seed(0)
    model = ThemeNet(PolicyValueNet(ModelConfig(1, 8))).eval()
    with psycopg.connect(dsn) as conn:
        pid, sid = seed_games(conn, 8)
        run_patterns(conn, model, "test", sid)
        # Only the player's own mistakes are stored: nothing to compare with.
        assert patterns.reference_rates(conn, pid) == {}
        old = patterns.REF_MIN_MISTAKES, patterns.REF_MIN_PLAYERS
        patterns.REF_MIN_MISTAKES, patterns.REF_MIN_PLAYERS = 1, 1
        try:
            rates = patterns.reference_rates(conn, -1)  # every stored mistake belongs to "another" player
        finally:
            patterns.REF_MIN_MISTAKES, patterns.REF_MIN_PLAYERS = old
        assert rates and all(0 < r <= 1 for r in rates.values())


def test_f1_thresholds_and_cluster():
    import numpy as np

    from skewer_ml.patterns import cluster
    from skewer_ml.puzzles import f1_thresholds

    rng = np.random.default_rng(0)
    y = (rng.random((400, 2)) < 0.1).astype(np.float32)
    # Inflated probabilities (as pos_weight produces): positives ~0.85, negatives ~0.6.
    probs = np.where(y > 0, 0.85, 0.6) + rng.normal(0, 0.03, y.shape)
    t, f = f1_thresholds(probs, y)
    assert (t > 0.6).all() and (t < 0.85).all() and (f > 0.9).all()

    centres = np.eye(64)[:4]
    emb = np.concatenate([c + rng.normal(0, 0.05, (30, 64)) for c in centres])
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    labels, sil = cluster(emb)
    assert len(set(labels.tolist())) == 4 and sil > 0.5
    assert cluster(emb[:10])[1] is None
