import math
from datetime import UTC, datetime, timedelta

import chess
import numpy as np
import pytest

from skewer_ml.historical_policy import HistoricalMixture, HistoricalPolicy, position_key
from skewer_ml.human_data import HumanPosition


def row(game_id=1, move="e2e4", board=None, ply=1):
    return HumanPosition(game_id, ply, board or chess.Board(), chess.Move.from_uci(move),
                         1500, 1500, "opening", None)


class UniformPolicy:
    name = "uniform"

    def logits(self, rows):
        return [np.zeros(value.board.legal_moves.count()) for value in rows]


def test_bayesian_counts_and_novel_backoff():
    history = HistoricalPolicy.fit([row(1), row(2), row(3, "d2d4")])
    board = chess.Board()
    moves = list(board.legal_moves)
    actual = history.distribution(board, np.ones(20), 2)
    expected = np.ones(20) * 0.02
    expected[moves.index(chess.Move.from_uci("e2e4"))] += 0.4
    expected[moves.index(chess.Move.from_uci("d2d4"))] += 0.2
    np.testing.assert_allclose(actual, expected)
    board.push_uci("e2e4")
    np.testing.assert_allclose(history.distribution(board, np.ones(20), 2), np.ones(20) / 20)
    np.testing.assert_allclose(history.distribution(chess.Board(), np.ones(20), math.inf), np.ones(20) / 20)


def test_transpositions_share_counts_without_sharing_opposite_turn():
    first, second = chess.Board(), chess.Board()
    for move in ("g1f3", "g8f6", "g2g3", "g7g6"):
        first.push_uci(move)
    for move in ("g2g3", "g7g6", "g1f3", "g8f6"):
        second.push_uci(move)
    assert position_key(first) == position_key(second)
    history = HistoricalPolicy.fit([row(1, "f1g2", first, 5)])
    assert position_key(second) in history.counts
    second.turn = chess.BLACK
    assert position_key(first) != position_key(second)


def test_key_preserves_castling_legal_ep_but_ignores_clocks_and_illegal_ep():
    board = chess.Board()
    board.push_uci("e2e4")
    other = board.copy()
    other.halfmove_clock, other.fullmove_number, other.ep_square = 20, 80, None
    assert position_key(other) == position_key(board)
    other.castling_rights = 0
    assert position_key(other) != position_key(board)
    board = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
    other = board.copy()
    other.ep_square = None
    assert position_key(board) != position_key(other)


def test_black_underpromotions_are_preserved():
    board = chess.Board("4k3/8/8/8/8/8/p7/4K3 b - - 0 1")
    history = HistoricalPolicy.fit([row(1, "a2a1n", board)])
    moves = list(board.legal_moves)
    probs = history.distribution(board, np.ones(len(moves)), 1)
    assert moves[int(probs.argmax())].uci() == "a2a1n"


def test_rejects_split_overlap_duplicate_rows_and_illegal_moves():
    with pytest.raises(ValueError, match="holdout"):
        HistoricalPolicy.fit([row()], holdout_game_ids={1})
    with pytest.raises(ValueError, match="duplicate"):
        HistoricalPolicy.fit([row(), row()])
    with pytest.raises(ValueError, match="illegal"):
        HistoricalPolicy.fit([row(move="e2e5")])
    mixture = HistoricalMixture(UniformPolicy(), HistoricalPolicy.fit([row()]))
    with pytest.raises(ValueError, match="overlap"):
        mixture.select_alpha([row()])


def test_recency_weights_use_training_reference_only():
    now = datetime(2026, 1, 2, tzinfo=UTC)
    dates = {1: now - timedelta(days=1), 2: now, 99: now + timedelta(days=100)}
    history = HistoricalPolicy.fit([row(1), row(2, "d2d4")], played_at=dates, half_life_days=1)
    assert history.counts[position_key(chess.Board())] == {"e2e4": 0.5, "d2d4": 1}
    assert history.metadata["referenceTime"] == now.isoformat()
    with pytest.raises(ValueError, match="missing"):
        HistoricalPolicy.fit([row(3)], played_at=dates, half_life_days=1)
    with pytest.raises(ValueError, match="precedes"):
        HistoricalPolicy.fit([row(2)], played_at=dates, half_life_days=1, reference_time=dates[1])


def test_validation_selects_helpful_history_without_mutating_counts():
    history = HistoricalPolicy.fit([row(1), row(2)])
    before = history.to_dict()
    mixture = HistoricalMixture(UniformPolicy(), history)
    report = mixture.select_alpha([row(3)], (1, 4))
    assert report["alpha"] == 1
    assert not report["genericFallback"]
    assert history.to_dict() == before
    probs = np.exp(mixture.logits([row(4)])[0])
    assert probs.sum() == pytest.approx(1)
    assert list(chess.Board().legal_moves)[int(probs.argmax())].uci() == "e2e4"


def test_validation_rejects_harmful_history_and_prefers_generic_on_ties():
    mixture = HistoricalMixture(UniformPolicy(), HistoricalPolicy.fit([row(1)]), 1)
    assert mixture.select_alpha([row(2, "d2d4")], (1, 4))["genericFallback"]
    assert math.isinf(mixture.alpha)
    board = chess.Board()
    board.push_uci("e2e4")
    assert mixture.select_alpha([row(2, "e7e5", board, 2)], (1,))["genericFallback"]


def test_serialization_is_stable_versioned_and_revalidates_legality(tmp_path):
    history = HistoricalPolicy.fit([row(2, "d2d4"), row(1)])
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    history.save(first)
    restored = HistoricalPolicy.load(first)
    restored.save(second)
    assert first.read_bytes() == second.read_bytes()
    assert restored.game_ids == {1, 2}
    payload = history.to_dict()
    payload["version"] = 99
    with pytest.raises(ValueError, match="version"):
        HistoricalPolicy.from_dict(payload)
    payload["version"] = 1
    payload["counts"] = {position_key(chess.Board()): {"e2e5": 1}}
    with pytest.raises(ValueError, match="illegal"):
        HistoricalPolicy.from_dict(payload)


@pytest.mark.parametrize("alpha", [0, -1, float("nan"), -float("inf")])
def test_invalid_alpha(alpha):
    with pytest.raises(ValueError, match="alpha"):
        HistoricalMixture(UniformPolicy(), HistoricalPolicy.fit([]), alpha)


@pytest.mark.parametrize("prior", [np.ones(19), np.full(20, np.nan), np.zeros(20), -np.ones(20)])
def test_invalid_prior(prior):
    with pytest.raises(ValueError):
        HistoricalPolicy.fit([]).distribution(chess.Board(), prior, 1)


def test_missing_neural_mass_is_an_error():
    class BrokenPolicy(UniformPolicy):
        def logits(self, rows):
            return [np.full(20, -np.inf)]
    with pytest.raises(ValueError, match="finite mass"):
        HistoricalMixture(BrokenPolicy(), HistoricalPolicy.fit([])).logits([row()])
