"""The "human view" of a position: the base network trained on real games of
one rating band. Gives win/draw/loss chances as a player of that rating would
experience them, and the moves such a player is likely to choose.

Uses the int8 ONNX models exported by ml/ (frontend/public/models). The
encoding mirrors ml/skewer_ml/encoding.py; tests/test_human.py checks both
against ml/tests/fixtures/encoding.json.
"""

from __future__ import annotations

import os
import threading

import chess
import numpy as np

PIECES = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING)
BANDS = (1100, 1500, 1900)


def encode_planes(board: chess.Board) -> np.ndarray:
    me = board.turn
    flip = me == chess.BLACK
    x = np.zeros((17, 64), dtype=np.float32)
    i = 0
    for color in (me, not me):
        for pt in PIECES:
            for sq in board.pieces(pt, color):
                x[i, chess.square_mirror(sq) if flip else sq] = 1
            i += 1
    rights = (board.has_kingside_castling_rights(me), board.has_queenside_castling_rights(me),
              board.has_kingside_castling_rights(not me), board.has_queenside_castling_rights(not me))
    for k, ok in enumerate(rights):
        if ok:
            x[12 + k] = 1
    if board.ep_square is not None and board.has_legal_en_passant():
        x[16, chess.square_mirror(board.ep_square) if flip else board.ep_square] = 1
    return x.reshape(17, 8, 8)


def move_index(move: chess.Move, turn: chess.Color) -> int:
    f, t = move.from_square, move.to_square
    if turn == chess.BLACK:
        f, t = chess.square_mirror(f), chess.square_mirror(t)
    return f * 64 + t


def band_for(rating: int) -> int:
    return 1100 if rating < 1450 else 1500 if rating < 1850 else 1900


class HumanModels:
    """Lazily loaded ONNX sessions, one per band."""

    def __init__(self, models_dir: str):
        self.dir = models_dir
        self._sessions: dict[int, object] = {}
        self._lock = threading.Lock()

    def available(self) -> list[int]:
        return [b for b in BANDS if os.path.exists(self._path(b))]

    def _path(self, band: int) -> str:
        return os.path.join(self.dir, f"base-{band}.onnx")

    def _session(self, band: int):
        with self._lock:
            if band not in self._sessions:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 1
                self._sessions[band] = ort.InferenceSession(self._path(band), opts, providers=["CPUExecutionProvider"])
            return self._sessions[band]

    def evaluate(self, board: chess.Board, rating: int, top: int = 5) -> dict:
        band = band_for(rating)
        if band not in self.available():
            raise LookupError(f"no human model for the {band} band")
        policy, wdl = self._session(band).run(["policy", "wdl"], {"planes": encode_planes(board)[None]})
        legal = [m for m in board.legal_moves if m.promotion in (None, chess.QUEEN)]
        logits = np.array([policy[0, move_index(m, board.turn)] for m in legal], dtype=np.float64)
        p = np.exp(logits - logits.max())
        p /= p.sum()
        order = np.argsort(-p)[:top]
        w = np.exp(wdl[0] - wdl[0].max())
        w /= w.sum()  # [loss, draw, win] for the side to move
        return {
            "band": band,
            "sideToMove": "white" if board.turn == chess.WHITE else "black",
            "sideToMoveChances": {"win": round(float(w[2]), 3), "draw": round(float(w[1]), 3), "loss": round(float(w[0]), 3)},
            "likelyMoves": [{"san": board.san(legal[i]), "probability": round(float(p[i]), 3)} for i in order],
        }
