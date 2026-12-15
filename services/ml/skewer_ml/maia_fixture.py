"""Generate the browser encoder contract from the pinned upstream implementation."""

import json
from pathlib import Path

import chess
from maia3.uci import parse_args

from .human_policy import history_tokens, legal_indices


def main():
    cfg = parse_args(["--model", "5m", "--device", "cpu"])
    cases = [(chess.STARTING_FEN, []), (chess.STARTING_FEN, ["e2e4"]),
             (chess.STARTING_FEN, ["e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3"]),
             ("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1", []),
             ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", []),
             ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", []),
             ("4k3/8/8/8/8/8/p7/4K3 b - - 0 1", [])]
    output = []
    for fen, moves in cases:
        board = chess.Board(fen)
        for move in moves:
            board.push_uci(move)
        output.append({"initialFen": fen, "moves": moves,
                       "ones": history_tokens(board, cfg).flatten().nonzero().flatten().tolist(),
                       "legal": {move.uci(): index for move, index in zip(board.legal_moves, legal_indices(board), strict=True)}})
    Path("tests/fixtures/maia-encoding.json").write_text(json.dumps(output, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
