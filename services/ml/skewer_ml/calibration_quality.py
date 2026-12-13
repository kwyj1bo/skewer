"""Public quality-v1 score and probability rules, shared with browser parity fixtures."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def loss_cp(best_cp: float, move_cp: float) -> float:
    """Scores use the mover's view. Clamp scores before subtracting them."""
    best = max(-1000.0, min(1000.0, best_cp))
    move = max(-1000.0, min(1000.0, move_cp))
    return max(0.0, min(1000.0, best - move))


def quality_probabilities(candidates: Sequence[dict[str, float]], temperature: float, penalty: float) -> list[float]:
    """Match apps/web/lib/bot/quality-policy.ts for positive personal temperatures."""
    if not candidates:
        raise ValueError("quality-v1 requires candidates")
    best = max(candidate["cp"] for candidate in candidates)
    return distribution([candidate["p"] for candidate in candidates],
                        [loss_cp(best, candidate["cp"]) for candidate in candidates], temperature, penalty).tolist()


def distribution(probabilities: Sequence[float], losses: Sequence[float], temperature: float, penalty: float) -> np.ndarray:
    """Use a stable softmax so tiny legal probabilities cannot underflow the total."""
    if not np.isfinite(temperature) or temperature <= 0 or not np.isfinite(penalty) or penalty < 0:
        raise ValueError("quality-v1 requires a positive temperature and nonnegative penalty")
    probabilities, losses = np.asarray(probabilities), np.asarray(losses)
    if (not len(probabilities) or probabilities.shape != losses.shape or not np.isfinite(probabilities).all()
            or not np.isfinite(losses).all()):
        raise ValueError("quality-v1 requires finite probabilities and losses of equal length")
    logits = np.log(np.maximum(probabilities, 1e-12)) / temperature - penalty * losses / 100
    weights = np.exp(logits - logits.max())
    return weights / weights.sum()
