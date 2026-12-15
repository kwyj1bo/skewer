from dataclasses import replace
from datetime import UTC, datetime

import chess
import numpy as np
import pytest

from skewer_ml.context_policy import ContextPolicy, features, fit_context
from skewer_ml.human_data import HumanPosition


class UniformPolicy:
    def logits(self, rows):
        return [np.zeros(row.board.legal_moves.count(), dtype=np.float32) for row in rows]


def row(game_id, move="e2e4", board=None):
    board = board or chess.Board()
    return HumanPosition(game_id, 1, board, chess.Move.from_uci(move), 1500, 1500,
                         "opening", 100, time_class="blitz", time_control="180+2",
                         played_at=datetime(2026, 12, 1, tzinfo=UTC), pre_move_clock_cs=18000)


def test_features_do_not_use_future_clock_outcome_or_labeled_move():
    original = row(1)
    changed = replace(original, clock_cs=1, outcome=2, played=chess.Move.from_uci("d2d4"))
    np.testing.assert_array_equal(features(original, True), features(changed, True))
    assert not np.array_equal(features(original, True), features(replace(original, pre_move_clock_cs=1), True))
    np.testing.assert_array_equal(features(original), features(replace(original, pre_move_clock_cs=1)))
    policy = ContextPolicy(UniformPolicy(), np.ones((11, 18)), include_clock=True)
    np.testing.assert_array_equal(policy.logits([original])[0], policy.logits([changed])[0])


def test_zero_residual_falls_back_to_neural_on_novel_legal_positions():
    board = chess.Board("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
    original = row(1, "a7a8n", board)
    np.testing.assert_array_equal(ContextPolicy(UniformPolicy()).logits([original])[0], np.zeros(board.legal_moves.count()))
    assert np.isfinite(features(original)).all()


def test_context_fit_uses_only_disjoint_training_and_validation():
    train, val = [row(i) for i in range(5)], [row(i) for i in range(5, 8)]
    policy, report = fit_context(UniformPolicy(), train, val, epochs=5)
    assert report["personal"]
    assert report["selectedValidationNll"] < report["baseValidationNll"]
    prediction = policy.logits([row(99)])[0]
    target = list(chess.Board().legal_moves).index(chess.Move.from_uci("e2e4"))
    assert np.exp(prediction[target]) / np.exp(prediction).sum() > 1 / len(prediction)
    with pytest.raises(ValueError, match="disjoint"):
        fit_context(UniformPolicy(), train, train)


def test_validation_failure_retains_generic_weights():
    policy, report = fit_context(UniformPolicy(), [row(i) for i in range(5)],
                                 [row(i, "a2a3") for i in range(5, 8)], epochs=4)
    assert not report["personal"]
    assert np.count_nonzero(policy.weights) == 0


def test_context_artifact_roundtrip(tmp_path):
    neural = UniformPolicy()
    weights = np.random.default_rng(7).normal(size=(11, 18)).astype(np.float32)
    policy = ContextPolicy(neural, weights, include_clock=True)
    path = tmp_path / "context.json"
    policy.save(path)
    restored = ContextPolicy.load(neural, path)
    np.testing.assert_array_equal(policy.logits([row(1)])[0], restored.logits([row(1)])[0])


def test_context_fitting_caches_frozen_neural_logits():
    class CountingPolicy(UniformPolicy):
        def __init__(self):
            self.calls = 0

        def logits(self, rows):
            self.calls += 1
            return super().logits(rows)

    neural = CountingPolicy()
    fit_context(neural, [row(i) for i in range(5)], [row(i) for i in range(5, 8)], epochs=4)
    assert neural.calls == 2


@pytest.mark.parametrize("kwargs", [{"epochs": 0}, {"l2": -1}, {"learning_rate": float("nan")}])
def test_context_configuration_rejects_invalid_optimization(kwargs):
    with pytest.raises(ValueError, match="configuration"):
        fit_context(UniformPolicy(), [row(1)], [row(2)], **kwargs)


def test_time_control_ablation_removes_class_base_and_increment(tmp_path):
    original = row(1)
    changed = replace(original, time_class="rapid", time_control="600+5")
    assert not np.array_equal(features(original), features(changed))
    np.testing.assert_array_equal(features(original, use_time_control=False), features(changed, use_time_control=False))
    policy = ContextPolicy(UniformPolicy(), np.ones((11, 18)), use_time_control=False)
    path = tmp_path / "no-time.json"
    policy.save(path)
    restored = ContextPolicy.load(UniformPolicy(), path)
    assert not restored.use_time_control
    np.testing.assert_array_equal(restored.logits([original])[0], restored.logits([changed])[0])
