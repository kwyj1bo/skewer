from dataclasses import replace
from types import SimpleNamespace

import chess
import pytest
import torch

import skewer_ml.maia_resume as resume_helpers
import skewer_ml.maia_training as training
from skewer_ml.human_data import HumanPosition
from skewer_ml.human_policy import MOVE_INDEX, MOVES
from skewer_ml.maia_training import TrainingConfig, train_personal


class TinyModel(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.scores = torch.nn.Parameter(torch.zeros(len(MOVES)))

    def forward(self, batch):
        noise = torch.nn.functional.dropout(torch.ones((len(batch), len(MOVES))), training=self.training) * 0.1
        return (self.scores[None, :] + noise,)


class TinyPolicy:
    name = "maia3-5m"

    def __init__(self, checkpoint):
        self.cfg = SimpleNamespace(checkpoint_path=str(checkpoint), device="cpu", history=8, include_time_info=False)
        self.model = TinyModel()

    def inputs(self, rows):
        return (torch.zeros(len(rows)),)


def examples():
    board = chess.Board()
    train = [HumanPosition(i, 1, board.copy(), chess.Move.from_uci("e2e4"), 1500, 1500, "opening", None)
             for i in range(4)]
    return train, [replace(train[0], game_id=9)]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    checkpoint = tmp_path / "base.pt"
    checkpoint.write_bytes(b"foundation-one")

    def evaluate(policy, rows):
        policy.model.eval()
        return {"nll": 3.0 - float(policy.model.scores[MOVE_INDEX["e2e4"]].detach()), "top1": 0.0}

    monkeypatch.setattr(training, "evaluate", evaluate)
    return checkpoint, tmp_path / "resume.pt"


def test_resume_rejects_changed_foundation_bytes(setup):
    checkpoint, resume = setup
    train, validation = examples()
    config = TrainingConfig(strategy="full", epochs=1)
    train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)
    checkpoint.write_bytes(b"foundation-two")
    with pytest.raises(ValueError, match="resume checkpoint"):
        train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)


def test_resume_rejects_different_history_with_identical_current_fen(setup):
    checkpoint, resume = setup
    a, b = chess.Board(), chess.Board()
    for move in ("g1f3", "g8f6", "f3g1", "f6g8"):
        a.push_uci(move)
    for move in ("b1c3", "b8c6", "c3b1", "c6b8"):
        b.push_uci(move)
    assert a.fen() == b.fen()
    train, validation = examples()
    train[0] = replace(train[0], board=a, ply=5)
    config = TrainingConfig(strategy="full", epochs=1)
    train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)
    train[0] = replace(train[0], board=b)
    with pytest.raises(ValueError, match="resume checkpoint"):
        train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)


def test_completed_early_stop_does_not_train_another_epoch(setup, monkeypatch):
    checkpoint, resume = setup
    monkeypatch.setattr(training, "evaluate", lambda policy, rows: {"nll": 3.0, "top1": 0.0})
    train, validation = examples()
    config = TrainingConfig(strategy="full", epochs=4, patience=1)
    first = train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)
    updates = []
    second = train_personal(TinyPolicy(checkpoint), train, validation, config, updates.append, resume)
    assert updates == []
    assert first["history"] == second["history"]


def test_interrupted_resume_matches_uninterrupted_training(setup):
    checkpoint, resume = setup
    train, validation = examples()
    config = TrainingConfig(strategy="full", epochs=3, patience=3, batch_size=2)
    expected_policy = TinyPolicy(checkpoint)
    expected = train_personal(expected_policy, train, validation, config)

    def interrupt(value):
        if value["epoch"] == 2:
            raise RuntimeError("simulate worker stop")

    with pytest.raises(RuntimeError, match="worker stop"):
        train_personal(TinyPolicy(checkpoint), train, validation, config, interrupt, resume)
    resumed_policy = TinyPolicy(checkpoint)
    actual = train_personal(resumed_policy, train, validation, config, resume_path=resume)
    assert actual["history"] == expected["history"]
    torch.testing.assert_close(resumed_policy.model.scores, expected_policy.model.scores, rtol=0, atol=0)


@pytest.mark.parametrize("change", ["model", "history", "upstream"])
def test_resume_rejects_changed_model_or_input_encoding(setup, monkeypatch, change):
    checkpoint, resume = setup
    train, validation = examples()
    config = TrainingConfig(strategy="full", epochs=1)
    train_personal(TinyPolicy(checkpoint), train, validation, config, resume_path=resume)
    policy = TinyPolicy(checkpoint)
    if change == "model":
        policy.name = "maia3-23m"
    elif change == "history":
        policy.cfg.history = 4
    else:
        monkeypatch.setattr(resume_helpers, "UPSTREAM_REVISION", "different-upstream-code")
    with pytest.raises(ValueError, match="resume checkpoint"):
        train_personal(policy, train, validation, config, resume_path=resume)
