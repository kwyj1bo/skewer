import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import chess
import numpy as np
import pytest
import torch

from skewer_ml.human_data import HumanGame
from skewer_ml.human_policy import MaiaPolicy
from skewer_ml.maia_experiment import personalize
from skewer_ml.maia_training import TrainingConfig


def test_training_only_history_survives_native_and_onnx_policy(tmp_path):
    checkpoint = os.environ.get("MAIA3_CHECKPOINT")
    if not checkpoint:
        pytest.skip("set MAIA3_CHECKPOINT for real historical export integration")
    torch.set_num_threads(2)
    games = []
    for i in range(140):
        board = chess.Board()
        board.push_uci("e2e4")
        board.push_uci("e7e5")
        rng = np.random.default_rng(i)
        for _ in range(8):
            legal = list(board.legal_moves)
            if not legal:
                break
            board.push(legal[int(rng.integers(len(legal)))])
        games.append(HumanGame(i, datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i),
                               tuple(m.uci() for m in board.move_stack), chess.WHITE, 1500, 1600, "blitz", "180"))
    result = personalize(MaiaPolicy(checkpoint), games, tmp_path, TrainingConfig(strategy="head", epochs=1))
    artifact = json.loads((tmp_path / "history.json").read_text())
    ids = set(artifact["history"]["gameIds"])
    assert ids == set(result["partitions"]["train"]["gameIds"])
    assert not ids & set(result["partitions"]["validation"]["gameIds"] + result["partitions"]["test"]["gameIds"])
    assert not result["historical"]["genericFallback"]
    assert result["personal"]
    assert result["export"]["top1Agreement"] == 1
    assert result["test"]["deployed"]["top1"] == result["test"]["selected"]["top1"]
    assert result["test"]["deployed"]["nll"] == pytest.approx(result["test"]["selected"]["nll"], abs=1e-5)
    assert Path(tmp_path / "personal.onnx").stat().st_size > 20_000_000
