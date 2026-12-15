"""Experimental frozen-neural policy with a small prediction-time context residual."""

import json
import time
from pathlib import Path

import chess
import numpy as np
import torch
import torch.nn.functional as F

from .human_data import time_control_seconds

CONTEXT_SIZE = 11
MOVE_SIZE = 18


class ContextPolicy:
    def __init__(self, neural, weights=None, include_clock=False, use_time_control=True):
        self.name = "context-residual"
        self.neural = neural
        self.include_clock = include_clock
        self.use_time_control = use_time_control
        self.weights = np.zeros((CONTEXT_SIZE, MOVE_SIZE), dtype=np.float32) if weights is None else np.asarray(weights, dtype=np.float32)
        if self.weights.shape != (CONTEXT_SIZE, MOVE_SIZE) or not np.isfinite(self.weights).all():
            raise ValueError("invalid context residual weights")

    def logits(self, rows):
        base = self.neural.logits(rows)
        return [np.asarray(logits) + features(row, self.include_clock, self.use_time_control) @ self.weights.ravel()
                for row, logits in zip(rows, base, strict=True)]

    def save(self, path):
        Path(path).write_text(json.dumps({"schema": 1, "includeClock": self.include_clock, "useTimeControl": self.use_time_control,
                                         "weights": self.weights.tolist()}, allow_nan=False) + "\n")

    @classmethod
    def load(cls, neural, path):
        artifact = json.loads(Path(path).read_text())
        if artifact.get("schema") != 1:
            raise ValueError("unsupported context artifact")
        return cls(neural, artifact["weights"], artifact["includeClock"], artifact.get("useTimeControl", True))


def fit_context(neural, train, validation, *, epochs=30, learning_rate=0.03, l2=0.01,
                batch_size=128, seed=7, include_clock=False, use_time_control=True):
    """Optimize only a linear residual; retain zero weights without validation improvement."""
    if not train or not validation or {r.game_id for r in train} & {r.game_id for r in validation}:
        raise ValueError("context fitting requires disjoint nonempty training and validation games")
    if min(epochs, batch_size) < 1 or not np.isfinite(learning_rate) or learning_rate <= 0 or not np.isfinite(l2) or l2 < 0:
        raise ValueError("invalid context training configuration")
    started = time.perf_counter()
    train_cache = cached_rows(neural, train, include_clock, use_time_control)
    val_cache = cached_rows(neural, validation, include_clock, use_time_control)
    weights = torch.zeros(CONTEXT_SIZE * MOVE_SIZE, requires_grad=True)
    optimizer = torch.optim.Adam([weights], lr=learning_rate)
    best = weights.detach().clone()
    baseline = cached_nll(val_cache, best)
    best_nll = baseline
    history = []
    rng = np.random.default_rng(seed)
    for epoch in range(epochs):
        order = rng.permutation(len(train_cache))
        for at in range(0, len(order), batch_size):
            batch = [train_cache[i] for i in order[at:at + batch_size]]
            loss = batch_loss(batch, weights) + l2 * weights.square().sum()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_([weights], 1.0)
            optimizer.step()
        score = cached_nll(val_cache, weights)
        history.append({"epoch": epoch + 1, "validationNll": score})
        if score < best_nll - 1e-4:
            best_nll, best = score, weights.detach().clone()
    policy = ContextPolicy(neural, best.numpy().reshape(CONTEXT_SIZE, MOVE_SIZE), include_clock, use_time_control)
    report = {"personal": best_nll < baseline - 1e-4, "baseValidationNll": baseline,
              "selectedValidationNll": best_nll, "history": history, "parameters": best.numel(),
              "trainSeconds": time.perf_counter() - started, "includeClock": include_clock, "useTimeControl": use_time_control,
              "config": {"epochs": epochs, "learningRate": learning_rate, "l2": l2,
                         "batchSize": batch_size, "seed": seed}}
    return policy, report


def features(row, include_clock=False, use_time_control=True):
    """Use no labeled move, outcome, or after-move clock in the prediction features."""
    control = time_control_seconds(row.time_control)
    base, increment = control if control is not None else (0.0, 0.0)
    clock = row.pre_move_clock_cs if include_clock else None
    context = np.array([1.0, float(row.time_class == "blitz"), float(row.time_class == "rapid"),
                        float(row.time_class not in {"blitz", "rapid"}),
                        min(1.0, np.log1p(base) / np.log1p(3600)),
                        min(1.0, np.log1p(increment) / np.log1p(60)),
                        float(row.phase == "opening"), float(row.phase == "middlegame"), float(row.phase == "endgame"),
                        min(1.0, max(0.0, clock / max(1, base * 100))) if clock is not None else 0.0,
                        float(clock is None)], dtype=np.float32)
    if not use_time_control:
        context[1:6] = 0
    descriptions = np.stack([move_features(row.board, move) for move in row.board.legal_moves])
    return (context[None, :, None] * descriptions[:, None, :]).reshape(len(descriptions), -1)


def move_features(board, move):
    piece = board.piece_type_at(move.from_square)
    result = np.zeros(MOVE_SIZE, dtype=np.float32)
    result[0] = 1
    result[piece] = 1
    result[7:10] = board.is_capture(move), board.gives_check(move), board.is_castling(move)
    if move.promotion:
        result[10 + (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN).index(move.promotion)] = 1
    # Normalize coordinates to the mover's perspective.
    origin = move.from_square if board.turn else chess.square_mirror(move.from_square)
    destination = move.to_square if board.turn else chess.square_mirror(move.to_square)
    result[14:18] = chess.square_file(origin) / 7, chess.square_rank(origin) / 7, chess.square_file(destination) / 7, chess.square_rank(destination) / 7
    return result


def cached_rows(neural, rows, include_clock, use_time_control):
    cache = []
    for at in range(0, len(rows), 32):
        chunk = rows[at:at + 32]
        for row, logits in zip(chunk, neural.logits(chunk), strict=True):
            legal = list(row.board.legal_moves)
            cache.append((torch.tensor(np.asarray(logits), dtype=torch.float32),
                          torch.from_numpy(features(row, include_clock, use_time_control)), legal.index(row.played)))
    return cache


def batch_loss(rows, weights):
    logits = torch.nn.utils.rnn.pad_sequence([r[0] for r in rows], batch_first=True, padding_value=float("-inf"))
    encoded = torch.nn.utils.rnn.pad_sequence([r[1] for r in rows], batch_first=True)
    return F.cross_entropy(logits + encoded @ weights, torch.tensor([r[2] for r in rows]))


def cached_nll(rows, weights):
    with torch.no_grad():
        total = sum(float(batch_loss(rows[at:at + 256], weights)) * len(rows[at:at + 256])
                    for at in range(0, len(rows), 256))
        return total / len(rows)
