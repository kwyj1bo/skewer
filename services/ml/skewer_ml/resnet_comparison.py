"""Adapt the existing ResNet on the same chronological games as Maia-3."""

import copy
import time

import numpy as np
import torch

from .bot import finetune
from .data import Positions
from .encoding import encode_board, move_index
from .human_benchmark import evaluate
from .human_policy import ResNetPolicy


def personalize_resnet(path, train_rows, validation, test, familiar):
    policy = ResNetPolicy(path)
    base = evaluate(policy, validation)
    started = time.perf_counter()
    tuned, history = finetune(policy.model, to_positions(train_rows), to_positions(validation), max_epochs=6)
    original = copy.deepcopy(policy.model)
    policy.model = tuned
    candidate = evaluate(policy, validation)
    personal = candidate["nll"] < base["nll"]
    if not personal:
        policy.model = original
    with torch.no_grad():
        best_temperature, best_nll = 1.0, float("inf")
        for temperature in np.linspace(0.5, 2, 16):
            nll = evaluate(policy, validation, temperature=temperature)["nll"]
            if nll < best_nll:
                best_temperature, best_nll = float(temperature), nll
    return ({"personal": personal, "base": base, "validation": candidate, "history": history,
             "trainSeconds": time.perf_counter() - started,
             "temperature": best_temperature, "test": evaluate(policy, test, familiar, best_temperature)}, policy)


def to_positions(rows):
    rows = [r for r in rows if r.played.promotion in (None, 5)]
    encodings = [encode_board(r.board) for r in rows]
    n = len(rows)
    return Positions(bitboards=np.array([e.bitboards for e in encodings], dtype=np.uint64),
                     castling=np.array([e.castling for e in encodings], dtype=np.uint8),
                     ep=np.array([e.ep for e in encodings], dtype=np.int8),
                     move=np.array([move_index(r.played, r.board.turn) for r in rows], dtype=np.int64),
                     wdl=np.array([r.outcome for r in rows], dtype=np.int64), elo=np.array([r.self_elo for r in rows], dtype=np.int32),
                     ply=np.array([r.ply for r in rows], dtype=np.int32), clock=np.zeros(n, dtype=np.int32),
                     game=np.array([r.game_id for r in rows], dtype=np.uint64))
