"""Post-hoc engine measurements. Never imported by policy inference or sampling."""

import os

import chess.engine
import numpy as np

from .human_policy import probabilities


def evaluate_quality(policy, rows, count: int, temperature: float = 1.0) -> dict:
    rng = np.random.default_rng(7)
    selected = [rows[i] for i in sorted(rng.choice(len(rows), min(count, len(rows)), replace=False))]
    groups = {"human": [], "sampled": []}
    phases = {phase: {"human": [], "sampled": []} for phase in ("opening", "middlegame", "endgame")}
    with chess.engine.SimpleEngine.popen_uci(os.environ.get("STOCKFISH_PATH", "stockfish")) as engine:
        engine.configure({"Threads": 1, "Hash": 16})
        name = engine.id.get("name")
        limit = chess.engine.Limit(nodes=10_000)
        for row in selected:
            legal = list(row.board.legal_moves)
            probs = probabilities(policy.logits([row])[0], temperature)
            move = legal[int(rng.choice(len(legal), p=probs))]
            # Reset search state for each measurement. A model's sampled reply must not
            # change the next human reference score through Stockfish's transposition table.
            best = engine.analyse(row.board, limit, game=object())["score"].pov(row.board.turn).score(mate_score=1000)
            for kind, candidate in (("human", row.played), ("sampled", move)):
                after = row.board.copy()
                after.push(candidate)
                score = engine.analyse(after, limit, game=object())["score"].pov(row.board.turn).score(mate_score=1000)
                loss = max(0, min(2000, best - score))
                groups[kind].append(loss)
                phases[row.phase][kind].append(loss)
    return {"engine": name, "nodes": 10_000, "samplePositions": len(selected), "seed": 7,
            "blunderThresholdCp": 200, "overall": {key: _summary(value) for key, value in groups.items()},
            "phases": {phase: {key: _summary(value) for key, value in values.items()} for phase, values in phases.items()}}


def _summary(losses) -> dict:
    if not losses:
        return {"positions": 0}
    return {"positions": len(losses), "meanLossCp": float(np.mean(losses)),
            "blunderFrequency": float(np.mean(np.array(losses) >= 200)),
            "lossCpPercentiles": np.percentile(losses, [0, 25, 50, 75, 95, 100]).tolist()}
