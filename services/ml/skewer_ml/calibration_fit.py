"""Fit penalties on validation games and report independent quality matching metrics."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

import numpy as np

from .calibration_data import PHASES, Sample, game_bucket, sample_summary
from .calibration_policy import CANDIDATE_NODES, ROOT_NODES, Evaluation
from .calibration_quality import distribution

MAX_CI_HALFWIDTH_CP = 50
MAX_PENALTY = 64.0
POLICY_SETTINGS = {"rootTopK": 3, "networkTopK": 8, "probabilityFloor": 1e-12,
                   "scoreClampCp": [-1000, 1000], "lossClampCp": [0, 1000],
                   "maxCiHalfwidthCp": MAX_CI_HALFWIDTH_CP, "mateScoreCp": 1000, "mateDistanceAffectsLoss": False,
                   "mateMerge": "shortest-verified", "engineInfo": "latest-unbounded-multipv"}


def queued_calibration(sha256: str) -> dict:
    empty = {"positions": 0, "games": 0, "humanMeanLossCp": 0.0, "botMeanLossCp": 0.0}
    return {"version": 1, "policyVersion": "quality-v1", "status": "queued", "modelSha256": sha256,
            "engine": {"name": "Stockfish (not started)", "nodes": CANDIDATE_NODES,
                       "rootNodes": ROOT_NODES, "candidateNodes": CANDIDATE_NODES, "threads": 1, "hashMb": 16},
            "parameters": {"penalty": 0.0}, "policy": dict(POLICY_SETTINGS), "validation": dict(empty),
            "test": {**empty, "gapCp": 0.0, "meanLossCi95": [0.0, 0.0], "moveMatch": 0.0}}


class Calibrator:
    """The evaluator is injected so sampling and fitting tests need no live engine."""

    def __init__(self, evaluator, temperature: float):
        if not np.isfinite(temperature) or temperature <= 0:
            raise ValueError("personal model temperature must be positive and finite")
        self.evaluator = evaluator
        self.temperature = temperature

    def run(self, validation: list[Sample], test: list[Sample], artifact: dict,
            progress: Callable[[dict], None]) -> dict:
        if {sample.game_id for sample in validation} & {sample.game_id for sample in test}:
            raise ValueError("validation and test games overlap")
        if any(game_bucket(sample.game_id) != bucket for samples, bucket in ((validation, 0), (test, 1))
               for sample in samples):
            raise ValueError("calibration partitions must use the training split")
        artifact = {**artifact, "status": "running", "engine": dict(self.evaluator.settings), "temperature": self.temperature,
                    "policy": dict(POLICY_SETTINGS),
                    "validation": {**artifact["validation"], **sample_summary(validation)},
                    "test": {**artifact["test"], **sample_summary(test)}}
        if not enough(validation) or not enough(test):
            return finish(artifact, "insufficient", "Each partition needs at least 24 positions from 12 games.")
        evaluated = self._evaluate(validation, "validation", artifact, progress)
        penalty = self.fit(evaluated)
        phases = {}
        for phase in PHASES:
            subset = [item for item in evaluated if item.sample.phase == phase]
            if len(subset) >= 24 and len({item.sample.game_id for item in subset}) >= 8:
                phases[phase] = {"penalty": self.fit(subset)}
        artifact["parameters"] = {"penalty": penalty}
        artifact["phases"] = phases
        artifact["validation"] = self._metrics(evaluated, artifact)
        # Fit completes before any test evaluation. Test outcomes never select penalties or phases.
        progress(artifact)
        tested = self._evaluate(test, "test", artifact, progress)
        metrics = self._metrics(tested, artifact)
        weights = [self.weights(item, _penalty(item, artifact)) for item in tested]
        metrics["moveMatch"] = float(np.mean([sum(weight for move, weight in zip(item.moves, distribution, strict=True)
                                                  if move == item.sample.played)
                                               for item, distribution in zip(tested, weights, strict=True)]))
        metrics["gapCp"] = metrics["botMeanLossCp"] - metrics["humanMeanLossCp"]
        bot_losses = [float(np.dot(item.losses, distribution)) for item, distribution in zip(tested, weights, strict=True)]
        gaps = [bot - item.human_loss for bot, item in zip(bot_losses, tested, strict=True)]
        metrics["meanLossCi95"] = cluster_ci(tested, gaps)
        metrics["botMeanLossCi95"] = cluster_ci(tested, bot_losses)
        metrics["ciMethod"] = "game-cluster percentile bootstrap, 2000 resamples, seed 7"
        metrics["ciTarget"] = "botMinusHumanMeanLossCp"
        artifact["test"] = metrics
        halfwidth = (metrics["meanLossCi95"][1] - metrics["meanLossCi95"][0]) / 2
        if halfwidth > MAX_CI_HALFWIDTH_CP:
            return finish(artifact, "limited", "Held-out uncertainty exceeds the predefined 50 cp CI half-width limit.")
        ready = abs(metrics["gapCp"]) <= max(15, halfwidth)
        return finish(artifact, "ready" if ready else "limited",
                      None if ready else "Held-out mean loss differs beyond the quality matching tolerance.")

    def fit(self, evaluated: list[Evaluation]) -> float:
        target = float(np.mean([item.human_loss for item in evaluated]))

        def mean_loss(penalty: float) -> float:
            return float(np.mean([np.dot(item.losses, self.weights(item, penalty)) for item in evaluated]))

        # Expected loss decreases with this exponential weight. Fit it without grid bias.
        if mean_loss(0) <= target:
            return 0.0
        if mean_loss(MAX_PENALTY) >= target:
            return MAX_PENALTY
        low, high = 0.0, MAX_PENALTY
        for _ in range(25):
            middle = (low + high) / 2
            if mean_loss(middle) > target:
                low = middle
            else:
                high = middle
        return (low + high) / 2

    def weights(self, item: Evaluation, penalty: float) -> np.ndarray:
        return distribution(item.probabilities, item.losses, self.temperature, penalty)

    def _evaluate(self, samples: list[Sample], partition: str, artifact: dict, progress: Callable) -> list[Evaluation]:
        evaluated = []
        for sample in samples:
            evaluated.append(self.evaluator.evaluate(sample))
            artifact["progress"] = {"partition": partition, "completed": len(evaluated), "total": len(samples)}
            progress(artifact)
        return evaluated

    def _metrics(self, evaluated: list[Evaluation], artifact: dict) -> dict:
        return {**sample_summary([item.sample for item in evaluated]),
                "humanMeanLossCp": float(np.mean([item.human_loss for item in evaluated])),
                "botMeanLossCp": float(np.mean([np.dot(item.losses, self.weights(item, _penalty(item, artifact)))
                                                for item in evaluated]))}


def enough(samples: list[Sample]) -> bool:
    return len(samples) >= 24 and len({sample.game_id for sample in samples}) >= 12


def finish(artifact: dict, status: str, reason: str | None = None) -> dict:
    result = {**artifact, "status": status, "completedAt": datetime.now(UTC).isoformat()}
    if reason:
        result["reason"] = reason
    else:
        result.pop("reason", None)
    return result


def cluster_ci(evaluated: list[Evaluation], values: list[float]) -> list[float]:
    """Resample whole games, retaining the position-weighted mean for unequal clusters."""
    clusters = defaultdict(list)
    for item, value in zip(evaluated, values, strict=True):
        clusters[item.sample.game_id].append(value)
    totals = np.array([sum(clusters[game]) for game in sorted(clusters)])
    sizes = np.array([len(clusters[game]) for game in sorted(clusters)])
    rng = np.random.default_rng(7)
    draws = rng.integers(0, len(totals), size=(2000, len(totals)))
    means = totals[draws].sum(axis=1) / sizes[draws].sum(axis=1)
    return np.quantile(means, [0.025, 0.975]).tolist()


def _penalty(item: Evaluation, artifact: dict) -> float:
    return artifact.get("phases", {}).get(item.sample.phase, artifact["parameters"])["penalty"]
