"""Board and move encoding shared by training, the ML worker and the browser.

Positions are always seen from the side to move: when Black is to move,
the board is mirrored vertically and the colours swap, so the network
learns one point of view ("my pieces", "their pieces").

Input planes (17 x 8 x 8):
    0-5   my pawns, knights, bishops, rooks, queens, king
    6-11  their pawns ... king
    12    I can castle king side      (all ones or all zeros)
    13    I can castle queen side
    14    they can castle king side
    15    they can castle queen side
    16    en passant target square    (one square set, only if a capture is possible)

Plane index = rank * 8 + file in the mirrored frame (a1 = 0, h8 = 63).

Moves are indexed as from_square * 64 + to_square in the same mirrored
frame (4096 classes). Promotions always use a queen; under-promotions are
rare in human games and the bot simply never plays them.

frontend/lib/bot/encoding.ts implements exactly the same scheme; the
fixture tests/fixtures/encoding.json keeps the two in step.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess
import numpy as np

N_PLANES = 17
N_MOVES = 4096
PIECE_ORDER = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING)


@dataclass(frozen=True)
class Encoded:
    """Compact form stored in Parquet: 12 bitboards plus flags."""

    bitboards: tuple[int, ...]  # 12 unsigned 64-bit ints
    castling: int  # bit 0..3 = planes 12..15
    ep: int  # square index in the mirrored frame, or -1


def _mirror(bb: int) -> int:
    return chess.flip_vertical(bb)


def encode_board(board: chess.Board) -> Encoded:
    me = board.turn
    flip = me == chess.BLACK
    bbs: list[int] = []
    for color in (me, not me):
        for pt in PIECE_ORDER:
            bb = int(board.pieces_mask(pt, color))
            bbs.append(_mirror(bb) if flip else bb)
    castling = 0
    if board.has_kingside_castling_rights(me):
        castling |= 1
    if board.has_queenside_castling_rights(me):
        castling |= 2
    if board.has_kingside_castling_rights(not me):
        castling |= 4
    if board.has_queenside_castling_rights(not me):
        castling |= 8
    ep = -1
    if board.ep_square is not None and board.has_legal_en_passant():
        ep = chess.square_mirror(board.ep_square) if flip else board.ep_square
    return Encoded(tuple(bbs), castling, ep)


def move_index(move: chess.Move, turn: chess.Color) -> int:
    f, t = move.from_square, move.to_square
    if turn == chess.BLACK:
        f, t = chess.square_mirror(f), chess.square_mirror(t)
    return f * 64 + t


def index_to_move(idx: int, board: chess.Board) -> chess.Move:
    """Turns a policy index back into a move on this board (queen promotion)."""
    f, t = divmod(idx, 64)
    if board.turn == chess.BLACK:
        f, t = chess.square_mirror(f), chess.square_mirror(t)
    piece = board.piece_type_at(f)
    promo = chess.QUEEN if piece == chess.PAWN and chess.square_rank(t) in (0, 7) else None
    return chess.Move(f, t, promotion=promo)


def legal_mask(board: chess.Board) -> np.ndarray:
    mask = np.zeros(N_MOVES, dtype=bool)
    for mv in board.legal_moves:
        if mv.promotion in (None, chess.QUEEN):
            mask[move_index(mv, board.turn)] = True
    return mask


_BIT_SHIFTS = np.arange(64, dtype=np.uint64)


def planes_from_arrays(bitboards: np.ndarray, castling: np.ndarray, ep: np.ndarray) -> np.ndarray:
    """Vectorised decode for training.

    bitboards: uint64 [N, 12]; castling: uint8 [N]; ep: int8 [N] -> float32 [N, 17, 8, 8]
    """
    n = bitboards.shape[0]
    bits = ((bitboards[:, :, None] >> _BIT_SHIFTS) & np.uint64(1)).astype(np.float32)  # [N,12,64]
    out = np.zeros((n, N_PLANES, 64), dtype=np.float32)
    out[:, :12] = bits
    for i in range(4):
        out[:, 12 + i] = ((castling >> i) & 1).astype(np.float32)[:, None]
    has_ep = ep >= 0
    out[np.nonzero(has_ep)[0], 16, ep[has_ep].astype(np.int64)] = 1.0
    return out.reshape(n, N_PLANES, 8, 8)


def encode_planes(board: chess.Board) -> np.ndarray:
    e = encode_board(board)
    return planes_from_arrays(
        np.array([e.bitboards], dtype=np.uint64), np.array([e.castling], dtype=np.uint8), np.array([e.ep], dtype=np.int8)
    )[0]
