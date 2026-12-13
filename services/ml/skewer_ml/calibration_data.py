"""Deterministic, bounded held-out samples with replayed standard-game history."""

from __future__ import annotations

import hashlib
import zlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import zip_longest

import chess
import psycopg

from .bot_data import MIN_CLOCK_CS

MAX_POSITIONS = 128
PHASES = ("opening", "middlegame", "endgame")


@dataclass(frozen=True)
class Sample:
    game_id: int
    ply: int
    board: chess.Board
    played: chess.Move
    phase: str


def game_bucket(game_id: int) -> int:
    """Keep the training worker's game-level split, including its byte order."""
    return zlib.crc32(game_id.to_bytes(8, "little")) % 7


def phase_of(board: chess.Board, ply: int) -> str:
    material = sum(value * len(board.pieces(piece, color))
                   for piece, value in ((chess.KNIGHT, 3), (chess.BISHOP, 3), (chess.ROOK, 5), (chess.QUEEN, 9))
                   for color in chess.COLORS)
    if material <= 26:
        return "endgame"
    return "opening" if ply <= 20 and material >= 52 else "middlegame"


class Sampler:
    """Keep one position per game/phase, then balance color and phase strata."""

    def __init__(self, limit: int = MAX_POSITIONS):
        if not 1 <= limit <= MAX_POSITIONS:
            raise ValueError("sample limit must be between 1 and 128")
        self.limit = limit
        self.strata = defaultdict(list)
        self.current_game = None
        self.current = {}

    def add(self, sample: Sample) -> None:
        if self.current_game != sample.game_id:
            self._flush()
            self.current_game = sample.game_id
        if game_bucket(sample.game_id) > 1:
            return
        rank = _rank(sample)
        previous = self.current.get(sample.phase)
        if previous is None or rank < _rank(previous):
            self.current[sample.phase] = sample

    def partitions(self) -> tuple[list[Sample], list[Sample]]:
        self._flush()
        partitions = []
        for bucket in (0, 1):
            strata = [self.strata[bucket, color, phase] for phase in PHASES for color in chess.COLORS]
            balanced = [sample for group in zip_longest(*strata) for sample in group if sample is not None]
            partitions.append(balanced[:self.limit])
        return tuple(partitions)

    def _flush(self) -> None:
        for sample in self.current.values():
            key = (game_bucket(sample.game_id), sample.board.turn, sample.phase)
            stratum = self.strata[key]
            stratum.append(sample)
            stratum.sort(key=_rank)
            del stratum[self.limit:]
        self.current.clear()


def load_samples(conn: psycopg.Connection, player_id: int, time_class: str,
                 created_at: datetime) -> tuple[list[Sample], list[Sample]]:
    """Read eligible player moves from the model's stored-game snapshot."""
    sampler = Sampler()
    with conn.cursor(name="calibration_samples") as rows:
        rows.itersize = 512
        rows.execute(
            """SELECT gm.game_id, gm.ply, p.fen, gm.move_uci, gm.white_moved
               FROM game_moves gm JOIN games g ON g.id=gm.game_id
               JOIN positions p ON p.hash=gm.hash_before
               WHERE gm.mover_id=%s AND (%s='all' OR g.time_class=%s)
                 AND (gm.clock_cs IS NULL OR gm.clock_cs >= %s) AND g.created_at <= %s AND g.played_at <= %s
                 AND ((gm.white_moved AND g.white_id=%s) OR (NOT gm.white_moved AND g.black_id=%s))
               ORDER BY gm.game_id, gm.ply""",
            (player_id, time_class, time_class, MIN_CLOCK_CS, created_at, created_at, player_id, player_id),
        )
        for game_id, ply, fen, uci, white_moved in rows:
            if game_bucket(game_id) > 1:
                continue
            try:
                board, played = chess.Board(fen), chess.Move.from_uci(uci)
            except ValueError:
                continue
            if board.is_valid() and board.turn == white_moved and played in board.legal_moves:
                sampler.add(Sample(game_id, ply, board, played, phase_of(board, ply)))
    partitions = sampler.partitions()
    game_ids = sorted({sample.game_id for partition in partitions for sample in partition})
    if not game_ids:
        return partitions
    histories = dict(conn.execute("SELECT id, moves_san FROM games WHERE id=ANY(%s)", (game_ids,)).fetchall())
    return tuple(_replay(partition, histories) for partition in partitions)


def sample_summary(samples: list[Sample]) -> dict:
    identities = ";".join(f"{sample.game_id}:{sample.ply}" for sample in samples)
    return {"positions": len(samples), "games": len({sample.game_id for sample in samples}),
            "sampleSha256": hashlib.sha256(identities.encode()).hexdigest(),
            "colors": {name: sum(sample.board.turn == color for sample in samples)
                       for color, name in ((chess.WHITE, "white"), (chess.BLACK, "black"))},
            "phases": {phase: sum(sample.phase == phase for sample in samples) for phase in PHASES}}


def _replay(samples: list[Sample], histories: dict[int, str]) -> list[Sample]:
    by_game = defaultdict(dict)
    for sample in samples:
        by_game[sample.game_id][sample.ply] = sample
    replayed = {}
    for game_id, selected in by_game.items():
        board = chess.Board()
        for ply, san in enumerate(histories.get(game_id, "").split(), 1):
            if ply > max(selected):
                break
            try:
                move = board.parse_san(san)
            except ValueError:
                break
            sample = selected.get(ply)
            # Stored FENs have no counters. Compare only the position and rights.
            if (sample is not None and move == sample.played and board.is_valid()
                    and board.fen().split()[:4] == sample.board.fen().split()[:4]):
                replayed[game_id, ply] = Sample(game_id, ply, board.copy(), move, phase_of(board, ply))
            board.push(move)
    return [replayed[s.game_id, s.ply] for s in samples if (s.game_id, s.ply) in replayed]


def _rank(sample: Sample) -> tuple[bytes, int, int]:
    digest = hashlib.sha256(f"{sample.game_id}:{sample.ply}".encode()).digest()
    return digest, sample.game_id, sample.ply
