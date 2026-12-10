import chess
import numpy as np
import torch

from skewer_ml.model import ModelConfig, PolicyValueNet
from skewer_ml.strength import mle_elo, model_move


def test_mle_elo():
    assert abs(mle_elo([(1500, 0.5)] * 20) - 1500) <= 5
    # Scoring 76% against 1500 is about +200.
    assert abs(mle_elo([(1500, 1.0)] * 76 + [(1500, 0.0)] * 24) - 1700) <= 10


def test_model_move_is_legal():
    torch.manual_seed(0)
    m = PolicyValueNet(ModelConfig(1, 8)).eval()
    b = chess.Board()
    rng = np.random.default_rng(0)
    for _ in range(30):
        if b.is_game_over():
            break
        mv = model_move(m, b, rng)
        assert mv in b.legal_moves
        b.push(mv)
