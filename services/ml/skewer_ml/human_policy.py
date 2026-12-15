"""Comparable legal-move policies. Evaluation engines have no role here."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Protocol

import chess
import numpy as np
import torch
from maia3.dataset import get_historical_tokens, get_legal_moves_mask, tokenize_board
from maia3.models import MAIA3Model
from maia3.uci import parse_args
from maia3.utils import get_all_possible_moves, mirror_move

from .encoding import encode_board, move_index, planes_from_arrays
from .human_data import HumanPosition
from .maia_foundation import FOUNDATIONS
from .train import load_model

UPSTREAM_REVISION = "1e13597c42d4858b7cfd7cfdae01e297263364b2"
WEIGHT_REVISION = "b6559de2398d7140b985f28fd2c19fb5e47ddabe"
OFFICIAL_SHA256 = "ba14208b2992d85502f5fb501934abf6aaaeb355e9f3fdf90e326911f562524f"
MOVES = get_all_possible_moves()
MOVE_INDEX = {move: i for i, move in enumerate(MOVES)}


class HumanPolicy(Protocol):
    name: str

    def logits(self, rows: list[HumanPosition]) -> list[np.ndarray]: ...


class ResNetPolicy:
    def __init__(self, path: str):
        self.name = Path(path).stem
        self.model = load_model(path).cpu().eval()

    @torch.no_grad()
    def logits(self, rows: list[HumanPosition]) -> list[np.ndarray]:
        enc = [encode_board(row.board) for row in rows]
        planes = planes_from_arrays(np.array([e.bitboards for e in enc], dtype=np.uint64),
                                    np.array([e.castling for e in enc]), np.array([e.ep for e in enc]))
        outputs = self.model(torch.from_numpy(planes))[0].numpy()
        result = []
        for output, row in zip(outputs, rows, strict=True):
            values = [output[move_index(move, row.board.turn)] if move.promotion in (None, chess.QUEEN)
                      else -np.inf for move in row.board.legal_moves]
            result.append(np.asarray(values))
        return result


class MaiaPolicy:
    def __init__(self, checkpoint: str, device: str = "cpu", model: str = "maia3-5m"):
        if model not in FOUNDATIONS:
            raise ValueError("unknown Maia-3 foundation")
        self.name = model
        self.cfg = parse_args(["--model", model, "--checkpoint-path", checkpoint,
                               "--device", device, "--no-use-amp", "--use-uci-history"])
        self.model = MAIA3Model(self.cfg).to(device)
        state = torch.load(checkpoint, map_location=device, weights_only=True)
        state = state.get("model_state_dict", state)
        # Reject partially loaded checkpoints rather than serving random missing layers.
        self.model.load_state_dict({key.replace("smolgen", "gab"): value for key, value in state.items()}, strict=True)
        self.model.eval()

    def inputs(self, rows: list[HumanPosition]) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        return (torch.stack([history_tokens(row.board, self.cfg) for row in rows]).to(self.cfg.device),
                torch.tensor([row.self_elo for row in rows], dtype=torch.long, device=self.cfg.device),
                torch.tensor([row.opponent_elo for row in rows], dtype=torch.long, device=self.cfg.device))

    @torch.no_grad()
    def logits(self, rows: list[HumanPosition]) -> list[np.ndarray]:
        self.model.eval()
        output = self.model(*self.inputs(rows))[0].float().cpu().numpy()
        return [output[i, legal_indices(row.board)] for i, row in enumerate(rows)]


def history_tokens(board: chess.Board, cfg) -> torch.Tensor:
    """Match upstream UCI history, including its per-position perspective changes."""
    previous = board.copy()
    tokens = deque([tokenize_board(previous)])
    while previous.move_stack and len(tokens) < cfg.history:
        previous.pop()
        tokens.appendleft(tokenize_board(previous))
    return get_historical_tokens(tokens, cfg, base=0.0, inc=0.0, clk_left_before=0.0, clk_ponder=0.0)


def legal_indices(board: chess.Board) -> list[int]:
    return [MOVE_INDEX[move.uci() if board.turn else mirror_move(move.uci())] for move in board.legal_moves]


def legal_mask(board: chess.Board) -> torch.Tensor:
    return get_legal_moves_mask(board, MOVE_INDEX)


def probabilities(logits: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    if logits.ndim != 1 or not len(logits) or np.isnan(logits).any() or np.isposinf(logits).any():
        raise ValueError("invalid legal policy logits")
    if not np.isfinite(temperature) or temperature < 0 or not np.isfinite(logits).any():
        raise ValueError("invalid policy temperature or no finite legal logits")
    if temperature == 0:
        result = np.zeros(len(logits))
        result[int(np.argmax(logits))] = 1
        return result
    weights = np.exp((logits - np.max(logits)) / temperature)
    return weights / weights.sum()


def sample_move(policy: HumanPolicy, row: HumanPosition, seed: int, temperature: float = 1.0) -> chess.Move:
    if row.board.is_game_over():
        raise ValueError("the game has ended")
    probs = probabilities(policy.logits([row])[0], temperature)
    return list(row.board.legal_moves)[int(np.random.default_rng(seed).choice(len(probs), p=probs))]
