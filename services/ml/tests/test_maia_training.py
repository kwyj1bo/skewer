import copy
import os
from datetime import UTC, datetime, timedelta

import chess
import numpy as np
import pytest
import torch

from skewer_ml.human_data import HumanGame, positions
from skewer_ml.human_policy import MaiaPolicy
from skewer_ml.maia_export import ExportRMSNorm, MaiaOnnxPolicy, export_policy
from skewer_ml.maia_training import TrainingConfig, train_personal, trainable_parameters


def test_export_rms_norm_matches_native():
    native = torch.nn.RMSNorm(16)
    torch.manual_seed(7)
    values = torch.randn(2, 64, 16)
    torch.testing.assert_close(ExportRMSNorm(native)(values), native(values))


@pytest.fixture
def policy():
    path = os.environ.get("MAIA3_CHECKPOINT")
    if not path:
        pytest.skip("set MAIA3_CHECKPOINT for official model training/export tests")
    torch.set_num_threads(2)
    return MaiaPolicy(path)


def examples():
    sequences = [("e2e4", "e7e5", "g1f3", "b8c6"), ("d2d4", "d7d5", "c2c4", "e7e6")]
    return [positions([HumanGame(i, datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=i), moves,
                                chess.WHITE, 1500, 1500, "blitz", "180")]) for i, moves in enumerate(sequences)]


def test_head_only_training_cannot_change_frozen_trunk(policy):
    before = copy.deepcopy(policy.model.state_dict())
    train, validation = examples()
    train_personal(policy, train, validation, TrainingConfig(strategy="head", epochs=1, batch_size=2))
    after = policy.model.state_dict()
    assert all(torch.equal(before[key], after[key]) for key in before if key.startswith("transformer."))


@pytest.mark.parametrize("strategy", ["head", "last2", "full"])
def test_parameter_strategies_have_explicit_scope(policy, strategy):
    parameters = trainable_parameters(policy.model, strategy)
    count = sum(p.numel() for p in parameters)
    total = sum(p.numel() for p in policy.model.parameters())
    assert count > 0
    assert (count == total) == (strategy == "full")
    if strategy != "full":
        assert not policy.model.gab_shared_weight.requires_grad


def test_training_rejects_game_leakage(policy):
    train, _ = examples()
    with pytest.raises(ValueError, match="disjoint"):
        train_personal(policy, train, train, TrainingConfig())


def test_export_matches_native_on_black_history_and_all_promotions(policy, tmp_path):
    from test_human_policy import row

    boards = [chess.Board(), chess.Board("4k3/P7/8/8/8/8/8/4K3 w - - 0 1"),
              chess.Board("4k3/8/8/8/8/8/p7/4K3 b - - 0 1"),
              chess.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1"),
              chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")]
    history = chess.Board()
    for uci in ["e2e4", "c7c5", "g1f3"]:
        history.push_uci(uci)
    boards.append(history)
    rows = [row(board) for board in boards]
    path = str(tmp_path / "maia.onnx")
    result = export_policy(policy, path, rows)
    assert result["top1Agreement"] == 1
    deployed = MaiaOnnxPolicy(path, policy)
    for native, exported in zip(policy.logits(rows), deployed.logits(rows), strict=True):
        np.testing.assert_allclose(native, exported, rtol=1e-3, atol=2e-3)
    assert isinstance(policy.model.transformer.layers[0].norm1, torch.nn.RMSNorm)
