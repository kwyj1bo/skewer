"""Compact personal updates through Maia-3's existing learned pathways."""

from __future__ import annotations

import math

import torch
from torch import nn
from torch.nn import functional as F

STRATEGY_CODES = {"lora4": 4, "lora8": 8, "player128": 128}


def install_adaptation(model: nn.Module, strategy: str) -> list[nn.Parameter]:
    """Freeze the foundation and return only personal parameters for optimization."""
    if strategy not in STRATEGY_CODES:
        raise ValueError("unknown compact adaptation strategy")
    if any(isinstance(module, (LowRankLinear, PlayerProjection)) for module in model.modules()):
        raise ValueError("model already has compact adaptation")
    replacements = _replacements(model, strategy)
    model.requires_grad_(False)
    for owner, name, replacement in replacements:
        setattr(owner, name, replacement)
    return [parameter for parameter in model.parameters() if parameter.requires_grad]


def merge_adaptation(model: nn.Module) -> nn.Module:
    """Merge personal updates in place and restore upstream state-dict names."""
    for owner in list(model.modules()):
        for name, child in list(owner.named_children()):
            if isinstance(child, (LowRankLinear, PlayerProjection)):
                setattr(owner, name, child.merged())
    return model


def compact_artifact(model: nn.Module) -> dict[str, torch.Tensor]:
    """Return CPU tensors only; record foundation hashes in the external manifest."""
    adapters = [module for module in model.modules() if isinstance(module, (LowRankLinear, PlayerProjection))]
    if not adapters:
        raise ValueError("model has no compact adaptation")
    strategy_code = 128 if isinstance(adapters[0], PlayerProjection) else adapters[0].rank
    artifact = {"_format": torch.tensor(1), "_strategy": torch.tensor(strategy_code)}
    for name, parameter in model.named_parameters():
        if name.endswith(("lora_a", "lora_b", "player_residual")):
            if not torch.isfinite(parameter).all():
                raise ValueError("nonfinite compact adaptation")
            artifact[name] = parameter.detach().cpu().clone()
    return artifact


def load_compact_artifact(model: nn.Module, artifact: dict[str, torch.Tensor]) -> list[nn.Parameter]:
    """Install a compact artifact onto an independently verified foundation."""
    if any(not isinstance(value, torch.Tensor) for value in artifact.values()):
        raise ValueError("compact artifact must contain tensors only")
    if _metadata(artifact, "_format") != 1:
        raise ValueError("unsupported compact artifact format")
    code = _metadata(artifact, "_strategy")
    strategies = {value: key for key, value in STRATEGY_CODES.items()}
    if code not in strategies:
        raise ValueError("unknown compact artifact strategy")
    parameters = install_adaptation(model, strategies[code])
    expected = {name: parameter for name, parameter in model.named_parameters() if parameter.requires_grad}
    updates = {name: value for name, value in artifact.items() if not name.startswith("_")}
    if set(updates) != set(expected):
        raise ValueError("compact artifact parameter names do not match foundation")
    for name, value in updates.items():
        if value.shape != expected[name].shape or not value.is_floating_point() or not torch.isfinite(value).all():
            raise ValueError(f"invalid compact artifact parameter: {name}")
    with torch.no_grad():
        for name, value in updates.items():
            expected[name].copy_(value)
    return parameters


class LowRankLinear(nn.Module):
    """Train BA with alpha equal to rank, so the update has unit scale."""

    def __init__(self, source: nn.Linear, rank: int):
        super().__init__()
        self.source = source
        self.rank = rank
        options = {"device": source.weight.device, "dtype": source.weight.dtype}
        self.lora_a = nn.Parameter(torch.empty(rank, source.in_features, **options))
        self.lora_b = nn.Parameter(torch.zeros(source.out_features, rank, **options))
        nn.init.kaiming_uniform_(self.lora_a, a=math.sqrt(5))

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.source(inputs) + F.linear(F.linear(inputs, self.lora_a), self.lora_b)

    def merged(self) -> nn.Linear:
        result = _copy_linear(self.source)
        with torch.no_grad():
            result.weight.add_(self.lora_b @ self.lora_a)
        return result


class PlayerProjection(nn.Module):
    """Add a player residual to the self-rating slot before its trained projection."""

    def __init__(self, source: nn.Linear, self_offset: int):
        super().__init__()
        self.source = source
        self.self_offset = self_offset
        self.player_residual = nn.Parameter(source.weight.new_zeros(128))

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        weight = self.source.weight[:, self.self_offset:self.self_offset + 128]
        return self.source(inputs) + F.linear(self.player_residual, weight)

    def merged(self) -> nn.Linear:
        result = _copy_linear(self.source)
        weight = self.source.weight[:, self.self_offset:self.self_offset + 128]
        with torch.no_grad():
            result.bias.add_(F.linear(self.player_residual, weight))
        return result


def _replacements(model: nn.Module, strategy: str) -> list[tuple[nn.Module, str, nn.Module]]:
    if strategy == "player128":
        source = model.token_projection
        if not isinstance(source, nn.Linear) or source.bias is None or model.cfg.dim_emb != 128:
            raise ValueError("player128 requires a biased projection and 128-dimensional rating slots")
        offset = source.in_features - 2 * model.cfg.dim_emb
        if offset < 0:
            raise ValueError("token projection does not contain two rating slots")
        return [(model, "token_projection", PlayerProjection(source, offset))]
    targets = [(model, name) for name in ("proj_sq_from", "proj_sq_to", "promo_bias_proj")]
    for layer in model.transformer.layers[-2:]:
        targets.extend((layer, name) for name in ("linear1", "linear2"))
    if len(model.transformer.layers) < 2 or any(not isinstance(getattr(owner, name), nn.Linear) for owner, name in targets):
        raise ValueError("LoRA requires two transformer blocks and linear policy projections")
    return [(owner, name, LowRankLinear(getattr(owner, name), STRATEGY_CODES[strategy])) for owner, name in targets]


def _copy_linear(source: nn.Linear) -> nn.Linear:
    result = nn.Linear(source.in_features, source.out_features, bias=source.bias is not None,
                       device=source.weight.device, dtype=source.weight.dtype)
    result.load_state_dict(source.state_dict())
    result.requires_grad_(False)
    result.train(source.training)
    return result


def _metadata(artifact: dict[str, torch.Tensor], name: str) -> int:
    value = artifact.get(name)
    if value is None or value.numel() != 1 or value.dtype != torch.int64:
        raise ValueError(f"invalid compact artifact metadata: {name}")
    return int(value.item())
