"""Compact updates preserve the foundation and export as ordinary linear layers."""

import copy
from types import SimpleNamespace

import pytest
import torch
from torch import nn

from skewer_ml.maia_adapters import (
    compact_artifact,
    install_adaptation,
    load_compact_artifact,
    merge_adaptation,
)


class ToyBlock(nn.Module):
    def __init__(self):
        super().__init__()
        self.linear1 = nn.Linear(8, 16)
        self.linear2 = nn.Linear(16, 8)

    def forward(self, inputs):
        return inputs + self.linear2(torch.relu(self.linear1(inputs)))


class ToyMaia(nn.Module):
    def __init__(self):
        super().__init__()
        self.cfg = SimpleNamespace(dim_emb=128)
        self.token_projection = nn.Linear(96 + 256, 8)
        self.transformer = nn.Module()
        self.transformer.layers = nn.ModuleList([ToyBlock() for _ in range(3)])
        self.proj_sq_from = nn.Linear(8, 8, bias=False)
        self.proj_sq_to = nn.Linear(8, 8, bias=False)
        self.promo_bias_proj = nn.Linear(8, 4, bias=False)

    def forward(self, inputs):
        hidden = self.token_projection(inputs)
        for layer in self.transformer.layers:
            hidden = layer(hidden)
        return (self.proj_sq_from(hidden) + self.proj_sq_to(hidden), self.promo_bias_proj(hidden))


@pytest.fixture
def foundation():
    torch.manual_seed(17)
    return ToyMaia().eval()


@pytest.mark.parametrize("strategy", ["lora4", "lora8", "player128"])
def test_zero_initialization_preserves_predictions(foundation, strategy):
    inputs = torch.randn(2, 64, 352)
    expected = foundation(inputs)
    parameters = install_adaptation(foundation, strategy)
    actual = foundation(inputs)
    assert parameters
    for before, after in zip(expected, actual):
        torch.testing.assert_close(after, before, rtol=0, atol=0)


@pytest.mark.parametrize("strategy", ["lora4", "lora8", "player128"])
def test_gradients_update_only_personal_parameters(foundation, strategy):
    original = {name: value.clone() for name, value in foundation.state_dict().items()}
    parameters = install_adaptation(foundation, strategy)
    optimizer = torch.optim.SGD(parameters, lr=0.1)
    inputs = torch.randn(2, 64, 352)
    for _ in range(2):
        optimizer.zero_grad()
        sum(value.square().mean() for value in foundation(inputs)).backward()
        optimizer.step()
    assert all(parameter.grad is not None and parameter.grad.abs().sum() > 0 for parameter in parameters)
    for name, parameter in foundation.named_parameters():
        if not parameter.requires_grad:
            assert parameter.grad is None
            torch.testing.assert_close(parameter, original[name.replace(".source", "")], rtol=0, atol=0)


@pytest.mark.parametrize("strategy", ["lora4", "lora8", "player128"])
def test_merge_restores_upstream_keys_and_predictions(foundation, strategy):
    original_keys = set(foundation.state_dict())
    parameters = install_adaptation(foundation, strategy)
    with torch.no_grad():
        for parameter in parameters:
            parameter.add_(torch.randn_like(parameter) * 0.01)
    inputs = torch.randn(2, 64, 352)
    expected = foundation(inputs)
    assert merge_adaptation(foundation) is foundation
    assert set(foundation.state_dict()) == original_keys
    for before, after in zip(expected, foundation(inputs)):
        torch.testing.assert_close(after, before, rtol=2e-5, atol=2e-6)
    assert all(not parameter.requires_grad for parameter in foundation.parameters())


@pytest.mark.parametrize("strategy", ["lora4", "lora8", "player128"])
def test_compact_artifact_roundtrip(foundation, strategy):
    restored = copy.deepcopy(foundation)
    parameters = install_adaptation(foundation, strategy)
    with torch.no_grad():
        for parameter in parameters:
            parameter.add_(torch.randn_like(parameter) * 0.01)
    artifact = compact_artifact(foundation)
    assert all(isinstance(value, torch.Tensor) for value in artifact.values())
    load_compact_artifact(restored, artifact)
    inputs = torch.randn(2, 64, 352)
    for before, after in zip(foundation(inputs), restored(inputs)):
        torch.testing.assert_close(after, before, rtol=0, atol=0)
    if strategy == "player128":
        assert sum(value.numel() for name, value in artifact.items() if not name.startswith("_")) == 128


def test_player_residual_uses_only_self_slot(foundation):
    original = copy.deepcopy(foundation.token_projection)
    install_adaptation(foundation, "player128")
    projection = foundation.token_projection
    with torch.no_grad():
        projection.player_residual.fill_(0.25)
    inputs = torch.randn(2, 64, 352)
    shifted = inputs.clone()
    shifted[:, :, 96:224] += 0.25
    torch.testing.assert_close(projection(inputs), original(shifted), rtol=2e-5, atol=2e-6)


def test_compact_artifact_rejects_corruption(foundation):
    install_adaptation(foundation, "player128")
    artifact = compact_artifact(foundation)
    artifact["token_projection.player_residual"][0] = float("nan")
    with pytest.raises(ValueError, match="invalid compact artifact parameter"):
        load_compact_artifact(ToyMaia(), artifact)


def test_install_rejects_duplicate_or_unknown_strategy(foundation):
    with pytest.raises(ValueError, match="unknown"):
        install_adaptation(foundation, "random")
    install_adaptation(foundation, "player128")
    with pytest.raises(ValueError, match="already"):
        install_adaptation(foundation, "lora4")
