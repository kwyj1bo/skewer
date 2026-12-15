"""Personalize Maia-3 using human moves, validation stopping, and untouched test games."""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass

import numpy as np
import torch
import torch.nn.functional as F
from maia3.utils import mirror_move

from .human_benchmark import evaluate
from .human_policy import MOVE_INDEX, legal_mask


@dataclass(frozen=True)
class TrainingConfig:
    strategy: str = "last2"
    epochs: int = 6
    patience: int = 2
    batch_size: int = 32
    learning_rate: float = 1e-4
    weight_decay: float = 1e-2
    seed: int = 7

    def validate(self) -> None:
        if self.strategy not in {"head", "last2", "full"}:
            raise ValueError("unknown personalization strategy")
        if min(self.epochs, self.patience, self.batch_size) < 1:
            raise ValueError("epochs, patience and batch size must be positive")
        if not np.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("learning rate must be positive")


def train_personal(policy, train, validation, config: TrainingConfig, progress=lambda value: None):
    config.validate()
    if not train or not validation or {r.game_id for r in train} & {r.game_id for r in validation}:
        raise ValueError("training and validation need nonempty, disjoint game partitions")
    torch.manual_seed(config.seed)
    model = policy.model
    parameters = trainable_parameters(model, config.strategy)
    optimizer = torch.optim.AdamW(parameters, lr=config.learning_rate, weight_decay=config.weight_decay)
    base_metrics = evaluate(policy, validation)
    best_nll, best_state = base_metrics["nll"], copy.deepcopy(model.state_dict())
    rng, history, bad = np.random.default_rng(config.seed), [], 0
    started = time.perf_counter()
    for epoch in range(config.epochs):
        model.train()
        order = rng.permutation(len(train))
        for at in range(0, len(order), config.batch_size):
            rows = [train[i] for i in order[at:at + config.batch_size]]
            logits = model(*policy.inputs(rows))[0]
            masks = torch.stack([legal_mask(r.board) for r in rows]).to(logits.device)
            targets = torch.tensor([MOVE_INDEX[r.played.uci() if r.board.turn else mirror_move(r.played.uci())]
                                    for r in rows], dtype=torch.long, device=logits.device)
            loss = F.cross_entropy(logits.masked_fill(~masks, float("-inf")), targets)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite personalization loss")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(parameters, 1.0)
            optimizer.step()
            progress({"stage": "training", "epoch": epoch + 1, "epochs": config.epochs,
                      "completed": min(at + config.batch_size, len(train)), "total": len(train)})
        metrics = evaluate(policy, validation)
        history.append({"epoch": epoch + 1, "nll": metrics["nll"], "top1": metrics["top1"]})
        if metrics["nll"] < best_nll - 1e-4:
            best_nll, best_state, bad = metrics["nll"], copy.deepcopy(model.state_dict()), 0
        else:
            bad += 1
            if bad >= config.patience:
                break
    model.load_state_dict(best_state)
    model.eval()
    # A generic checkpoint stays explicitly generic when adaptation does not improve validation NLL.
    return {"base": base_metrics, "tuned": evaluate(policy, validation), "history": history,
            "personal": best_nll < base_metrics["nll"] - 1e-4,
            "train_seconds": round(time.perf_counter() - started, 3),
            "trainableParameters": sum(p.numel() for p in parameters)}


def trainable_parameters(model, strategy: str):
    prefixes = ("proj_sq_from", "proj_sq_to", "promo_bias_proj")
    if strategy == "last2":
        n = len(model.transformer.layers)
        prefixes += (f"transformer.layers.{n - 2}.", f"transformer.layers.{n - 1}.", "transformer.norm.")
    for name, parameter in model.named_parameters():
        parameter.requires_grad = strategy == "full" or name.startswith(prefixes)
    return [parameter for parameter in model.parameters() if parameter.requires_grad]


def fit_temperature(policy, validation) -> float:
    if not validation:
        raise ValueError("temperature fitting requires validation games")
    totals = np.zeros(31)
    temperatures = np.linspace(0.5, 2.0, len(totals))
    for at in range(0, len(validation), 32):
        rows = validation[at:at + 32]
        for row, logits in zip(rows, policy.logits(rows), strict=True):
            target = list(row.board.legal_moves).index(row.played)
            for i, temperature in enumerate(temperatures):
                values = (logits.astype(np.float64) - np.max(logits)) / temperature
                totals[i] += np.log(np.exp(values).sum()) - values[target]
    return float(temperatures[int(totals.argmin())])
