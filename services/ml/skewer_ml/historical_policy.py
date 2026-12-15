"""Training-only human move counts with a validated neural-prior mixture."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Protocol

import chess
import numpy as np

from .human_data import HumanPosition

FORMAT_VERSION = 1
DEFAULT_ALPHAS = (math.inf, 64.0, 16.0, 4.0, 1.0)


class LegalPolicy(Protocol):
    name: str

    def logits(self, rows: list[HumanPosition]) -> list[np.ndarray]: ...


class HistoricalPolicy:
    """Store effective move counts; unseen positions use the neural prior unchanged."""

    def __init__(self, counts: dict[str, dict[str, float]], game_ids: set[int], metadata: dict | None = None):
        self.counts = counts
        self.game_ids = frozenset(game_ids)
        self.metadata = metadata or {}
        self._validate()

    @classmethod
    def fit(cls, rows: list[HumanPosition], *, holdout_game_ids: set[int] | None = None,
            played_at: dict[int, datetime] | None = None, half_life_days: float | None = None,
            reference_time: datetime | None = None) -> HistoricalPolicy:
        """Only pass training rows. Reserve validation and test game IDs explicitly."""
        game_ids = {row.game_id for row in rows}
        if game_ids & (holdout_game_ids or set()):
            raise ValueError("training rows overlap reserved holdout games")
        weights, metadata = _recency_weights(game_ids, played_at, half_life_days, reference_time)
        counts = defaultdict(lambda: defaultdict(float))
        seen = set()
        for row in rows:
            _validate_row(row)
            identity = (row.game_id, row.ply)
            if identity in seen:
                raise ValueError("duplicate game position in training rows")
            seen.add(identity)
            counts[position_key(row.board)][row.played.uci()] += weights[row.game_id]
        return cls({key: dict(value) for key, value in counts.items()}, game_ids, metadata)

    def distribution(self, board: chess.Board, prior: np.ndarray, alpha: float) -> np.ndarray:
        """Combine counts and prior as (counts + alpha * prior) / (n + alpha)."""
        _validate_alpha(alpha)
        moves = list(board.legal_moves)
        prior = _normalized(prior, len(moves))
        observed = self.counts.get(position_key(board), {})
        if not observed or math.isinf(alpha):
            return prior.copy()
        counts = np.array([observed.get(move.uci(), 0.0) for move in moves], dtype=np.float64)
        total = counts.sum()
        return (counts + alpha * prior) / (total + alpha)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), sort_keys=True, allow_nan=False) + "\n")

    def to_dict(self) -> dict:
        return {"version": FORMAT_VERSION, "gameIds": sorted(self.game_ids),
                "counts": self.counts, "metadata": self.metadata}

    @classmethod
    def load(cls, path: str | Path) -> HistoricalPolicy:
        return cls.from_dict(json.loads(Path(path).read_text()))

    @classmethod
    def from_dict(cls, payload: dict) -> HistoricalPolicy:
        if payload.get("version") != FORMAT_VERSION:
            raise ValueError("unsupported historical policy version")
        ids = payload["gameIds"]
        if not isinstance(ids, list) or any(type(value) is not int for value in ids) or len(ids) != len(set(ids)):
            raise ValueError("invalid training game IDs")
        return cls(payload["counts"], set(ids), payload.get("metadata", {}))

    def _validate(self) -> None:
        if not isinstance(self.counts, dict) or not isinstance(self.metadata, dict):
            raise TypeError("invalid historical policy storage")
        for key, counts in self.counts.items():
            board = chess.Board(key + " 0 1")
            if position_key(board) != key or not counts:
                raise ValueError("noncanonical or empty historical position")
            for uci, value in counts.items():
                if chess.Move.from_uci(uci) not in board.legal_moves:
                    raise ValueError("illegal historical move")
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                    raise ValueError("invalid historical move count")


class HistoricalMixture:
    def __init__(self, neural: LegalPolicy, history: HistoricalPolicy, alpha: float = math.inf):
        _validate_alpha(alpha)
        self.neural, self.history, self.alpha = neural, history, alpha
        self.name = f"{neural.name}-historical"

    def logits(self, rows: list[HumanPosition]) -> list[np.ndarray]:
        outputs = self.neural.logits(rows)
        if len(outputs) != len(rows):
            raise ValueError("neural policy returned the wrong batch size")
        result = []
        for row, logits in zip(rows, outputs, strict=True):
            prior = _softmax(logits, row.board.legal_moves.count())
            probs = self.history.distribution(row.board, prior, self.alpha)
            with np.errstate(divide="ignore"):
                result.append(np.log(probs))
        return result

    def select_alpha(self, validation: list[HumanPosition],
                     candidates: tuple[float, ...] = DEFAULT_ALPHAS) -> dict:
        """Select on validation NLL; ties keep the generic neural policy."""
        if not validation:
            raise ValueError("validation rows are required")
        if self.history.game_ids & {row.game_id for row in validation}:
            raise ValueError("validation games overlap historical training games")
        options = list(dict.fromkeys([math.inf, *candidates]))
        for alpha in options:
            _validate_alpha(alpha)
        priors = self.neural.logits(validation)
        if len(priors) != len(validation):
            raise ValueError("neural policy returned the wrong batch size")
        losses = {alpha: [] for alpha in options}
        for row, logits in zip(validation, priors, strict=True):
            _validate_row(row)
            moves = list(row.board.legal_moves)
            prior = _softmax(logits, len(moves))
            target = moves.index(row.played)
            for alpha in options:
                probability = self.history.distribution(row.board, prior, alpha)[target]
                losses[alpha].append(-math.log(max(float(probability), np.finfo(float).tiny)))
        scores = {alpha: float(np.mean(values)) for alpha, values in losses.items()}
        self.alpha = math.inf
        for alpha in options:
            if scores[alpha] < scores[self.alpha] - 1e-12:
                self.alpha = alpha
        return {"alpha": None if math.isinf(self.alpha) else self.alpha,
                "genericFallback": math.isinf(self.alpha), "validationPositions": len(validation),
                "validationGameIds": sorted({row.game_id for row in validation}),
                "scores": [{"alpha": None if math.isinf(alpha) else alpha, "nll": scores[alpha]}
                           for alpha in options]}


def position_key(board: chess.Board) -> str:
    """Share transpositions, but preserve turn, castling rights, and legal en passant."""
    if board.chess960 or not board.is_valid():
        raise ValueError("historical policies require valid standard chess positions")
    return board.epd(en_passant="legal")


def _validate_row(row: HumanPosition) -> None:
    position_key(row.board)
    if row.played not in row.board.legal_moves:
        raise ValueError("human training move is illegal")


def _validate_alpha(alpha: float) -> None:
    if math.isnan(alpha) or alpha <= 0:
        raise ValueError("alpha must be positive or infinity")


def _normalized(prior: np.ndarray, size: int) -> np.ndarray:
    prior = np.asarray(prior, dtype=np.float64)
    if size == 0 or prior.shape != (size,) or not np.isfinite(prior).all() or (prior < 0).any():
        raise ValueError("invalid legal neural probabilities")
    total = prior.sum()
    if not math.isfinite(total) or total <= 0:
        raise ValueError("neural probabilities have no mass")
    return prior / total


def _softmax(logits: np.ndarray, size: int) -> np.ndarray:
    logits = np.asarray(logits, dtype=np.float64)
    if logits.shape != (size,) or size == 0 or np.isnan(logits).any() or np.isposinf(logits).any():
        raise ValueError("invalid legal neural logits")
    if not np.isfinite(logits).any():
        raise ValueError("neural logits have no finite mass")
    return _normalized(np.exp(logits - logits.max()), size)


def _recency_weights(ids: set[int], played_at: dict[int, datetime] | None,
                    half_life: float | None, reference: datetime | None) -> tuple[dict[int, float], dict]:
    if half_life is None:
        if reference is not None:
            raise ValueError("recency reference requires a half-life")
        return dict.fromkeys(ids, 1.0), {"weighting": "uniform"}
    if not math.isfinite(half_life) or half_life <= 0 or not played_at or not ids:
        raise ValueError("recency weighting requires a positive half-life and training dates")
    if not ids <= played_at.keys():
        raise ValueError("missing training game dates")
    reference = reference or max(played_at[game_id] for game_id in ids)
    weights = {}
    for game_id in ids:
        age = (reference - played_at[game_id]).total_seconds() / 86400
        if age < 0:
            raise ValueError("recency reference precedes a training game")
        weights[game_id] = max(math.exp2(-age / half_life), np.finfo(float).tiny)
    return weights, {"weighting": "exponential", "halfLifeDays": half_life,
                     "referenceTime": reference.isoformat()}
