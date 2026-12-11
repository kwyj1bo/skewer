"""Writes tests/fixtures/encoding.json: positions with their expected planes and legal move indices.

The TypeScript encoder (frontend/lib/bot/encoding.ts) is tested against the
same file, so the browser and the training code cannot drift apart.

    uv run python -m skewer_ml.fixture
"""

import json

import chess

from .encoding import encode_planes, legal_mask, move_index

FENS = [
    chess.STARTING_FEN,
    "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
    "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    "r3k2r/8/8/8/8/8/8/R3K2R b Kq - 0 1",
    "8/P7/8/8/8/8/7p/K6k w - - 0 1",
    "8/P7/8/8/8/8/7p/K6k b - - 0 1",
    "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 7",
]


def build() -> dict:
    out = []
    for fen in FENS:
        b = chess.Board(fen)
        planes = encode_planes(b)
        out.append({
            "fen": fen,
            "ones": [int(i) for i in planes.reshape(-1).nonzero()[0]],
            "legal": sorted(int(i) for i in legal_mask(b).nonzero()[0]),
            "moves": {mv.uci(): move_index(mv, b.turn) for mv in b.legal_moves if mv.promotion in (None, chess.QUEEN)},
        })
    return {"planes": 17, "positions": out}


if __name__ == "__main__":
    with open("tests/fixtures/encoding.json", "w") as f:
        json.dump(build(), f, indent=1)
