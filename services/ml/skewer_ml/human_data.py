"""Human supervision with replayed history and chronological game partitions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

import chess
import psycopg

from .calibration_data import phase_of


@dataclass(frozen=True)
class HumanGame:
    id: int
    played_at: datetime
    moves: tuple[str, ...]
    color: chess.Color
    self_elo: int
    opponent_elo: int
    time_class: str
    time_control: str
    clocks: tuple[int | None, ...] = ()
    result: str = "1/2-1/2"

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(" ".join(self.moves).encode()).hexdigest()


@dataclass(frozen=True)
class HumanPosition:
    game_id: int
    ply: int
    board: chess.Board
    played: chess.Move
    self_elo: int
    opponent_elo: int
    phase: str
    clock_cs: int | None
    outcome: int = 1

    @property
    def key(self) -> str:
        return self.board.epd()


def load_games(conn: psycopg.Connection, player_id: int, time_class: str) -> list[HumanGame]:
    """Read full games, including moves by both sides, without changing the database."""
    if time_class not in {"all", "bullet", "blitz", "rapid", "classical", "correspondence"}:
        raise ValueError("invalid time class")
    records = conn.execute(
        """SELECT g.id,g.played_at,g.moves_san,g.white_id,g.white_rating,g.black_rating,
                  g.time_class,g.time_control,p.platform,g.result
           FROM games g JOIN players p ON p.id=%s
           WHERE (g.white_id=%s OR g.black_id=%s) AND (%s='all' OR g.time_class=%s)
           ORDER BY g.played_at,g.id""", (player_id, player_id, player_id, time_class, time_class),
    ).fetchall()
    ids = [row[0] for row in records]
    clocks = {}
    if ids:
        for game_id, values in conn.execute(
            "SELECT game_id,array_agg(clock_cs ORDER BY ply) FROM game_moves WHERE game_id=ANY(%s) GROUP BY game_id",
            (ids,),
        ):
            clocks[game_id] = tuple(values)
    games = []
    for gid, played_at, sans, white_id, white_elo, black_elo, tc, control, platform, result in records:
        board, moves = chess.Board(), []
        try:
            for san in sans.split():
                move = board.parse_san(san)
                moves.append(move.uci())
                board.push(move)
        except ValueError:
            continue
        if not moves:
            continue
        color = white_id == player_id
        own, other = (white_elo, black_elo) if color else (black_elo, white_elo)
        # Preserve the existing approximate cross-platform mapping, without inventing missing ratings.
        shift = 300 if platform == "chesscom" else 0
        if own <= 0 or other <= 0:
            continue
        games.append(HumanGame(gid, played_at, tuple(moves), color, own + shift, other + shift,
                               tc, control, clocks.get(gid, ()), result))
    return deduplicate(games)


def deduplicate(games: list[HumanGame]) -> list[HumanGame]:
    """Keep identical complete move sequences in only one game partition."""
    seen, unique = set(), []
    for game in sorted(games, key=lambda g: (g.played_at, g.id)):
        if game.fingerprint not in seen:
            seen.add(game.fingerprint)
            unique.append(game)
    return unique


def chronological_split(games: list[HumanGame]) -> tuple[list[HumanGame], list[HumanGame], list[HumanGame]]:
    """Use oldest 70%, next 15%, newest 15%; keep timestamp ties together."""
    ordered = deduplicate(games)
    if len(ordered) < 10:
        raise ValueError("at least 10 distinct games are required for chronological holdouts")
    first, second = int(len(ordered) * 0.7), int(len(ordered) * 0.85)
    while first > 0 and ordered[first - 1].played_at == ordered[first].played_at:
        first -= 1
    while second < len(ordered) and ordered[second - 1].played_at == ordered[second].played_at:
        second += 1
    if first == 0 or second == len(ordered) or first == second:
        raise ValueError("game timestamps cannot produce three independent chronological partitions")
    return ordered[:first], ordered[first:second], ordered[second:]


def positions(games: list[HumanGame]) -> list[HumanPosition]:
    """Retain human moves and actual history, including low-clock moves and underpromotions."""
    rows = []
    for game in games:
        board, current = chess.Board(), []
        try:
            for ply, uci in enumerate(game.moves, 1):
                move = chess.Move.from_uci(uci)
                if move not in board.legal_moves:
                    raise ValueError("illegal game move")
                if board.turn == game.color and not board.is_game_over():
                    clock = game.clocks[ply - 1] if len(game.clocks) >= ply else None
                    result = {"1-0": 1, "0-1": -1}.get(game.result, 0)
                    current.append(HumanPosition(game.id, ply, board.copy(stack=7), move, game.self_elo,
                                                 game.opponent_elo, phase_of(board, ply), clock,
                                                 (result if game.color else -result) + 1))
                board.push(move)
        except ValueError:
            continue
        rows.extend(current)
    return rows


def manifest(games: list[HumanGame]) -> dict:
    content = "\n".join(f"{g.id}:{g.played_at.isoformat()}:{g.fingerprint}" for g in games)
    return {"games": len(games), "sha256": hashlib.sha256(content.encode()).hexdigest(),
            "first": games[0].played_at.isoformat() if games else None,
            "last": games[-1].played_at.isoformat() if games else None,
            "gameIds": [g.id for g in games]}
