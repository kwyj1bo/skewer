import os
from collections import deque

import chess
import numpy as np
import pytest
import torch
from maia3.dataset import get_historical_tokens, tokenize_board
from maia3.uci import Maia3UCIEngine, parse_args

from skewer_ml.human_data import HumanPosition
from skewer_ml.human_policy import MaiaPolicy, history_tokens, legal_indices, probabilities, sample_move


def row(board):
    return HumanPosition(1, board.ply() + 1, board, next(iter(board.legal_moves), chess.Move.null()),
                         1500, 1800, "middlegame", None)


@pytest.mark.parametrize("moves", [[], ["e2e4"], ["e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3"]])
def test_history_matches_upstream_replay(moves):
    cfg = parse_args(["--model", "5m", "--device", "cpu", "--use-uci-history"])
    board = chess.Board()
    history = deque([tokenize_board(board)], maxlen=cfg.history)
    for move in moves:
        board.push_uci(move)
        history.append(tokenize_board(board))
    expected = get_historical_tokens(history, cfg, 0, 0, 0, 0)
    torch.testing.assert_close(history_tokens(board, cfg), expected, rtol=0, atol=0)


@pytest.mark.parametrize("fen", [chess.STARTING_FEN, "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1",
                                     "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
                                     "4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
                                     "4k3/8/8/8/8/8/p7/4K3 b - - 0 1"])
def test_all_legal_moves_have_distinct_vocabulary_entries(fen):
    board = chess.Board(fen)
    indices = legal_indices(board)
    assert len(indices) == len(set(indices)) == board.legal_moves.count()
    assert all(0 <= index < 4352 for index in indices)
    if "P7" in fen or "p7" in fen:
        assert len([index for index in indices if index >= 4096]) == 4


def test_sampling_keeps_model_mistakes_and_is_reproducible(monkeypatch):
    board = chess.Board()
    target = list(board.legal_moves).index(chess.Move.from_uci("f2f3"))

    class Policy:
        def logits(self, rows):
            values = np.full(board.legal_moves.count(), -1000.0)
            values[target] = 1
            return [values]

    monkeypatch.setenv("STOCKFISH_PATH", "/does-not-exist")
    first = sample_move(Policy(), row(board), seed=7)
    monkeypatch.delenv("STOCKFISH_PATH")
    assert sample_move(Policy(), row(board), seed=7) == first == chess.Move.from_uci("f2f3")


@pytest.mark.parametrize("values", [[], [np.nan], [np.inf], [-np.inf]])
def test_bad_predictions_fail_transparently(values):
    with pytest.raises(ValueError):
        probabilities(np.array(values))


@pytest.mark.parametrize("initial,moves", [
    (chess.STARTING_FEN, []),
    (chess.STARTING_FEN, ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]),
    ("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1", []),
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", []),
    ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", []),
    ("4k3/8/8/8/8/8/p7/4K3 b - - 0 1", []),
])
def test_official_checkpoint_parity(initial, moves):
    checkpoint = os.environ.get("MAIA3_CHECKPOINT")
    if not checkpoint:
        pytest.skip("set MAIA3_CHECKPOINT for real upstream parity")
    policy = MaiaPolicy(checkpoint)
    engine = Maia3UCIEngine(policy.cfg)
    engine.model = policy.model
    engine.temperature = 0
    board = chess.Board(initial)
    for uci in moves:
        board.push_uci(uci)
    engine.board = board
    history = deque()
    replay = board.root()
    history.append(tokenize_board(replay))
    for move in board.move_stack:
        replay.push(move)
        history.append(tokenize_board(replay))
    engine.history = history
    engine.self_elo, engine.oppo_elo = 1500, 1800
    move, _ = engine.score_moves()
    assert sample_move(policy, row(board), seed=7, temperature=0) == move
    with torch.no_grad():
        direct = policy.model(engine._tokens_from_history(history)[None], torch.tensor([1500]), torch.tensor([1800]))[0]
    np.testing.assert_allclose(policy.logits([row(board)])[0], direct[0, legal_indices(board)].numpy(), rtol=0, atol=0)
