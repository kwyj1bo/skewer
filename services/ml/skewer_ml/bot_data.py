"""Streaming personal-bot datasets and deterministic game-level partitions."""

from __future__ import annotations

import zlib
from array import array
from dataclasses import dataclass

import chess
import numpy as np
import psycopg

from .data import Positions
from .encoding import encode_board

MIN_POSITIONS = 600
MIN_CLOCK_CS = 2000


@dataclass
class PlayerData:
    pos: Positions
    games: int
    available_positions: int | None = None
    available_games: int | None = None
    position_limit: int | None = 100_000
    sampled_positions: int | None = None


def load_player(conn: psycopg.Connection, player_id: int, time_class: str | None = None, *,
                max_positions: int | None = 100_000) -> PlayerData:
    """Stream all eligible moves, or an explicitly bounded recent sample."""
    time_class = None if time_class in (None, "", "all") else time_class
    if max_positions is not None and max_positions < MIN_POSITIONS:
        raise ValueError(f"max_positions must be at least {MIN_POSITIONS}")
    available_positions, available_games = conn.execute(
        """SELECT count(*), count(DISTINCT gm.game_id) FROM game_moves gm JOIN games g ON g.id=gm.game_id
           WHERE gm.mover_id=%s AND (%s::text IS NULL OR g.time_class=%s)
           AND (gm.clock_cs IS NULL OR gm.clock_cs >= %s)""",
        (player_id, time_class, time_class, MIN_CLOCK_CS),
    ).fetchone()
    query = """SELECT gm.game_id, gm.ply, p.fen, gm.move_uci, g.result, gm.white_moved, gm.clock_cs
               FROM game_moves gm JOIN positions p ON p.hash = gm.hash_before
               JOIN games g ON g.id = gm.game_id
               WHERE gm.mover_id = %s AND (%s::text IS NULL OR g.time_class = %s)
               AND (gm.clock_cs IS NULL OR gm.clock_cs >= %s)
               ORDER BY g.played_at DESC, gm.game_id, gm.ply"""
    params = (player_id, time_class, time_class, MIN_CLOCK_CS)
    if max_positions is not None:
        query += " LIMIT %s"
        params += (max_positions,)
    bbs, cast, ep = array("Q"), array("B"), array("b")
    mv, wdl, ply, game = array("q"), array("q"), array("i"), array("Q")
    sampled = 0
    with conn.cursor(name="bot_training_rows") as rows:
        rows.itersize = 512
        rows.execute(query, params)
        for game_id, p, fen, uci, result, white_moved, clock in rows:
            sampled += 1
            board = chess.Board(fen)
            move = chess.Move.from_uci(uci)
            if move.promotion not in (None, chess.QUEEN) or move not in board.legal_moves:
                continue
            e = encode_board(board)
            f, t = move.from_square, move.to_square
            if board.turn == chess.BLACK:
                f, t = chess.square_mirror(f), chess.square_mirror(t)
            res = {"1-0": 1, "0-1": -1}.get(result, 0)
            bbs.extend(e.bitboards)
            cast.append(e.castling)
            ep.append(e.ep)
            mv.append(f * 64 + t)
            wdl.append((res if white_moved else -res) + 1)
            ply.append(p)
            game.append(game_id)
    n = len(mv)
    pos = Positions(
        bitboards=np.frombuffer(bbs, dtype=np.uint64).reshape(n, 12), castling=np.frombuffer(cast, dtype=np.uint8),
        ep=np.frombuffer(ep, dtype=np.int8), move=np.frombuffer(mv, dtype=np.int64), wdl=np.frombuffer(wdl, dtype=np.int64),
        elo=np.zeros(n, dtype=np.int32), ply=np.frombuffer(ply, dtype=np.int32), clock=np.zeros(n, dtype=np.int32),
        game=np.frombuffer(game, dtype=np.uint64),
    )
    return PlayerData(pos, len(set(game)), available_positions, available_games, max_positions, sampled)


def split_train_val_test(pos: Positions) -> tuple[Positions, Positions, Positions]:
    """Reserve separate games for tuning and independent reporting."""
    buckets = np.array([zlib.crc32(int(g).to_bytes(8, "little")) % 7 for g in pos.game])
    return tuple(pos.take(np.nonzero(mask)[0]) for mask in (buckets > 1, buckets == 0, buckets == 1))
