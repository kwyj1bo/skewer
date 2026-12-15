"""Reusable predictions and paired uncertainty without repeated model inference."""

import time

import numpy as np

from .human_policy import probabilities


class CachedPolicy:
    def __init__(self, policy, rows, batch_size=32):
        self.name = policy.name
        self.values = {}
        started = time.perf_counter()
        for at in range(0, len(rows), batch_size):
            chunk = rows[at:at + batch_size]
            for row, logits in zip(chunk, policy.logits(chunk), strict=True):
                self.values[(row.game_id, row.ply)] = logits.copy()
        self.inference_seconds = time.perf_counter() - started

    def logits(self, rows):
        return [self.values[(r.game_id, r.ply)] for r in rows]


class TemperedPolicy:
    def __init__(self, policy, temperature):
        self.policy, self.temperature = policy, temperature
        self.name = policy.name

    def logits(self, rows):
        return [v / self.temperature for v in self.policy.logits(rows)]


def paired_bootstrap(base, candidate, rows, replicates=2000):
    games = {}
    for row, a, b in zip(rows, base.logits(rows), candidate.logits(rows), strict=True):
        target = list(row.board.legal_moves).index(row.played)
        pa, pb = probabilities(a), probabilities(b)
        games.setdefault(row.game_id, []).append((float(b.argmax() == target) - float(a.argmax() == target),
                                                  -np.log(max(pb[target], 1e-30)) + np.log(max(pa[target], 1e-30))))
    sums = np.array([np.sum(values, axis=0) for values in games.values()])
    counts = np.array([len(values) for values in games.values()])
    rng = np.random.default_rng(7)
    draws = rng.integers(0, len(games), (replicates, len(games)))
    deltas = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)[:, None]
    bounds = np.percentile(deltas, [2.5, 97.5], axis=0)
    return {"top1Delta": float(sums[:, 0].sum() / counts.sum()), "top1Delta95": bounds[:, 0].tolist(),
            "nllDelta": float(sums[:, 1].sum() / counts.sum()), "nllDelta95": bounds[:, 1].tolist(),
            "games": len(games), "replicates": replicates, "seed": 7}
