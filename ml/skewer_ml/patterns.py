"""The `ml.patterns` job: names the tactical patterns behind a player's mistakes.

For every judged mistake or blunder of the scouted player:
  * missed  = theme probabilities in the position before the move
              (the tactic they did not find);
  * allowed = theme probabilities in the position after the move
              (the tactic they handed the opponent);
  * an embedding of the position before the move.
Embeddings are stored in pgvector (similar-mistake search) and clustered
with HDBSCAN to find mistakes that look alike. The summary is written into
the scout's report (report.patterns), next to the Stockfish-based numbers.
"""

from __future__ import annotations

import json
import logging
from collections import Counter

import chess
import numpy as np
import psycopg
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

from .encoding import encode_board
from .jobs import Job, Permanent
from .puzzles import THEMES, load_theme_model, predict

log = logging.getLogger("skewer.patterns")

THRESHOLD = 0.5  # fallback when the model has no calibrated per-theme thresholds (puzzles.calibrate)
LABELS = {
    "fork": "forks", "pin": "pins", "skewer": "skewers", "discoveredAttack": "discovered attacks",
    "doubleCheck": "double checks", "hangingPiece": "hanging pieces", "trappedPiece": "trapped pieces",
    "backRankMate": "back-rank mates", "mateIn1": "mates in one", "mateIn2": "mates in two", "mate": "mating attacks",
    "deflection": "deflections", "attraction": "attraction sacrifices", "sacrifice": "sacrifices",
    "clearance": "clearance moves", "interference": "interference", "xRayAttack": "x-ray attacks",
    "intermezzo": "in-between moves", "capturingDefender": "removing the defender", "exposedKing": "exposed kings",
    "kingsideAttack": "kingside attacks", "promotion": "promotions", "advancedPawn": "advanced pawns",
    "quietMove": "quiet moves", "defensiveMove": "defensive moves", "zugzwang": "zugzwang",
}


def load_mistakes(conn: psycopg.Connection, player_id: int, scout_id: str | None = None) -> list[dict]:
    """The player's mistakes, limited to the scout's games when it has a manifest.

    Without the manifest a rapid report would show patterns from bullet games scouted
    earlier. Scouts finished before manifests existed fall back to all of the player's games.
    """
    scoped = scout_id is not None and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM scout_games WHERE scout_id = %s)", (scout_id,)).fetchone()[0]
    rows = conn.execute(
        """SELECT m.game_id, m.ply, p.fen, m.played_uci, m.best_uci, m.judgement, m.win_drop, m.phase, g.url
           FROM mistakes m JOIN positions p ON p.hash = m.hash_before JOIN games g ON g.id = m.game_id
           WHERE m.mover_id = %s AND m.judgement IN ('mistake', 'blunder')
             AND (NOT %s OR m.game_id IN (SELECT game_id FROM scout_games WHERE scout_id = %s))
           ORDER BY m.win_drop DESC LIMIT 2000""",
        (player_id, scoped, scout_id),
    ).fetchall()
    keys = ["game_id", "ply", "fen", "played", "best", "judgement", "win_drop", "phase", "url"]
    return [dict(zip(keys, r)) for r in rows]


def encode_pair(fen: str, played: str) -> tuple[tuple, tuple] | None:
    b = chess.Board(fen)
    mv = chess.Move.from_uci(played)
    if mv not in b.legal_moves:
        return None
    before = encode_board(b)
    b.push(mv)
    return (before, encode_board(b)) if not b.is_game_over() else (before, before)


def arrays(encs: list) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return (np.array([e.bitboards for e in encs], dtype=np.uint64), np.array([e.castling for e in encs], dtype=np.uint8),
            np.array([e.ep for e in encs], dtype=np.int8))


REF_MIN_MISTAKES = 300  # reference rates need this many mistakes ...
REF_MIN_PLAYERS = 5  # ... from at least this many other players


def reference_rates(conn: psycopg.Connection, player_id: int, thresholds: np.ndarray | None = None) -> dict[str, float]:
    """Share of mistakes in which each theme was missed, over every other scouted player.

    The theme model learned on puzzles, and real mistake positions are not puzzles: it
    flags some themes (trapped pieces, for one) far more often than puzzles contain them.
    So a player's rates are compared with other players' rates from the same model,
    never with puzzle prevalence. Empty until there is enough data."""
    th = thresholds if thresholds is not None else np.full(len(THEMES), THRESHOLD)
    cols = ", ".join(f"sum((coalesce((missed->>'{t}')::float, 0) >= %(th{i})s)::int)" for i, t in enumerate(THEMES))
    params = {"p": player_id, **{f"th{i}": float(v) for i, v in enumerate(th)}}
    row = conn.execute(
        f"SELECT count(*), count(DISTINCT player_id), {cols} FROM mistake_embeddings WHERE player_id <> %(p)s", params,
    ).fetchone()
    n, players = row[0], row[1]
    if n < REF_MIN_MISTAKES or players < REF_MIN_PLAYERS:
        return {}
    return {t: c / n for t, c in zip(THEMES, row[2:]) if c > 0}


def summarise(mistakes: list[dict], missed: np.ndarray, allowed: np.ndarray, clusters: np.ndarray,
              base_rates: dict[str, float] | None = None, thresholds: np.ndarray | None = None) -> dict:
    """Theme counts per mistake. With base_rates (see reference_rates), each theme also gets
    a lift: its share among this player's mistakes divided by its share among other players'
    mistakes. Forks are the most common theme for almost everyone, so the lift names what
    stands out for this player."""
    n = len(mistakes)
    base_rates = base_rates or {}
    th = thresholds if thresholds is not None else np.full(len(THEMES), THRESHOLD, dtype=np.float32)

    def theme_table(probs: np.ndarray) -> list[dict]:
        out = []
        for i, t in enumerate(THEMES):
            hit = np.nonzero(probs[:, i] >= th[i])[0]
            if len(hit) < 2:
                continue
            ex = sorted(hit, key=lambda k: -probs[k, i])[:3]
            row = {"theme": t, "label": LABELS.get(t, t), "count": len(hit), "share": round(len(hit) / n, 3),
                   "examples": [{"gameId": mistakes[k]["game_id"], "ply": mistakes[k]["ply"]} for k in ex]}
            if t in base_rates:
                row["lift"] = round(len(hit) / n / base_rates[t], 2)
            out.append(row)
        return sorted(out, key=lambda r: -r["count"])[:8]

    groups = []
    for c in sorted(set(clusters.tolist()) - {-1}):
        idx = np.nonzero(clusters == c)[0]
        themes = Counter()
        for k in idx:
            for i in np.nonzero(missed[k] >= th)[0]:
                themes[THEMES[i]] += 1
        phases = Counter(mistakes[k]["phase"] for k in idx)
        groups.append({
            "size": len(idx), "themes": [LABELS.get(t, t) for t, _ in themes.most_common(3)], "phase": phases.most_common(1)[0][0],
            "examples": [{"gameId": mistakes[k]["game_id"], "ply": mistakes[k]["ply"]} for k in idx[:3]],
        })
    groups.sort(key=lambda g: -g["size"])
    missed_t, allowed_t = theme_table(missed), theme_table(allowed)
    headline = []
    if missed_t:
        headline.append(f"Most often misses {missed_t[0]['label']} ({missed_t[0]['count']} of {n} mistakes).")
    if allowed_t:
        headline.append(f"Most often allows {allowed_t[0]['label']} ({allowed_t[0]['count']} of {n} mistakes).")
    standout = standout_theme(missed_t, n)
    if standout:
        headline.append(f"Misses {standout['label']} {standout['lift']:.1f}x as often as other players "
                        f"({standout['count']} of {n} mistakes).")
    return {"mistakes": n, "missed": missed_t, "allowed": allowed_t, "clusters": groups[:6], "headline": headline,
            "calibrated": thresholds is not None}


def standout_theme(table: list[dict], n: int) -> dict | None:
    """The missed theme with the highest lift, if it is not already the most common one.
    Needs at least 3 mistakes and 5% of them, so one odd game does not make a headline."""
    cands = [r for r in table[1:] if r.get("lift", 0) >= 1.5 and r["count"] >= max(3, 0.05 * n)]
    return max(cands, key=lambda r: r["lift"]) if cands else None


def cluster(emb: np.ndarray, ks: range = range(3, 9), seed: int = 0) -> tuple[np.ndarray, float | None]:
    """Groups mistakes whose positions look alike: KMeans on the unit embeddings, k picked by cosine silhouette.

    HDBSCAN was tried first: on real players' mistakes it put ~70% of points in one blob
    (the embedding has no dense, separated regions), so it named nothing useful. The
    silhouette (~0.2 on real data) is returned so the report can say how weak the grouping is."""
    if len(emb) < 20:
        return np.full(len(emb), -1), None
    best, best_s = None, -1.0
    for k in ks:
        if k >= len(emb) // 5:
            break
        lab = KMeans(k, n_init=10, random_state=seed).fit_predict(emb)
        sc = float(silhouette_score(emb, lab, metric="cosine"))
        if sc > best_s:
            best, best_s = lab, sc
    return (best, round(best_s, 3)) if best is not None else (np.full(len(emb), -1), None)


def run_patterns(conn: psycopg.Connection, model, model_name: str, scout_id: str) -> dict:
    row = conn.execute("SELECT player_id FROM scouts WHERE id = %s", (scout_id,)).fetchone()
    if row is None:
        raise Permanent(f"scout {scout_id} not found")
    player_id = row[0]
    mistakes, befores, afters = [], [], []
    for m in load_mistakes(conn, player_id, scout_id):
        pair = encode_pair(m["fen"], m["played"])
        if pair:
            mistakes.append(m)
            befores.append(pair[0])
            afters.append(pair[1])
    if len(mistakes) < 3:
        summary = {"mistakes": len(mistakes), "missed": [], "allowed": [], "clusters": [], "headline": [], "calibrated": False}
    else:
        missed, emb = predict(model, *arrays(befores), dev="cpu")
        allowed, _ = predict(model, *arrays(afters), dev="cpu")
        clusters, silhouette = cluster(emb)
        th = getattr(model, "thresholds", None)
        summary = summarise(mistakes, missed, allowed, clusters, reference_rates(conn, player_id, th), th)
        summary["silhouette"] = silhouette
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO mistake_embeddings (game_id, ply, player_id, embedding, missed, allowed, cluster, model)
                   VALUES (%s, %s, %s, %s::vector, %s, %s, %s, %s)
                   ON CONFLICT (game_id, ply) DO UPDATE SET embedding = EXCLUDED.embedding, missed = EXCLUDED.missed,
                     allowed = EXCLUDED.allowed, cluster = EXCLUDED.cluster, model = EXCLUDED.model, created_at = now()""",
                [(m["game_id"], m["ply"], player_id, "[" + ",".join(f"{v:.5f}" for v in emb[k]) + "]",
                  json.dumps({t: round(float(missed[k, i]), 3) for i, t in enumerate(THEMES) if missed[k, i] >= 0.2}),
                  json.dumps({t: round(float(allowed[k, i]), 3) for i, t in enumerate(THEMES) if allowed[k, i] >= 0.2}),
                  int(clusters[k]), model_name) for k, m in enumerate(mistakes)],
            )
    summary["model"] = model_name
    conn.execute("UPDATE scouts SET report = jsonb_set(report, '{patterns}', %s::jsonb) WHERE id = %s AND report IS NOT NULL",
                 (json.dumps(summary), scout_id))
    conn.execute("SELECT pg_notify('scout_events', %s)", (scout_id,))
    conn.commit()
    return summary


def handle_patterns(dsn: str, model_path: str):
    model = None

    def handler(job: Job) -> None:
        nonlocal model
        if model is None:
            model = load_theme_model(model_path)
        with psycopg.connect(dsn) as conn:
            s = run_patterns(conn, model, "themes-v1", job.payload["scoutId"])
            log.info("patterns for scout %s: %s", job.payload["scoutId"], " ".join(s["headline"]) or "none")
    return handler
