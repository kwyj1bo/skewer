"""Export a generic official model for local/CI browser parity tests, without training claims."""

import argparse
import json
from pathlib import Path

import chess
import torch

from .human_data import HumanPosition
from .human_policy import MaiaPolicy
from .maia_export import export_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(2)
    policy = MaiaPolicy(args.checkpoint)
    board = chess.Board()
    sample = HumanPosition(0, 1, board, chess.Move.from_uci("e2e4"), 1500, 1500, "opening", None)
    args.out.mkdir(parents=True, exist_ok=True)
    exported = export_policy(policy, str(args.out / "generic.onnx"), [sample])
    (args.out / "metrics.json").write_text(json.dumps({"personal": False, "games": 0, "loaded_positions": 0,
        "conditioning": {"selfElo": 1500, "opponentElo": 1500, "history": 8, "timeInfo": False}, "export": exported}) + "\n")


if __name__ == "__main__":
    main()
