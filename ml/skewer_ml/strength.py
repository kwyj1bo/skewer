"""Estimates how strong a model plays, by matches against rating-limited Stockfish.

    uv run python -m skewer_ml.strength --model runs/base-1500/model.pt --elos 1350 1600 1850 --games 40

The model plays without search: it samples a move from its policy (like the
bot does in the browser, temperature 1, top-8). Stockfish uses
UCI_LimitStrength with UCI_Elo (calibrated by the Stockfish team against
CCRL at 120s+1s, so the scale is not Lichess's; treat the result as a
relative strength check between our models, not an exact rating).
Colours alternate. The rating estimate is the maximum-likelihood Elo
given all results (logistic model, 400-point scale).
"""

from __future__ import annotations

import argparse
import json
import math
import shutil

import chess
import chess.engine
import numpy as np
import torch

from .encoding import encode_planes, index_to_move, legal_mask
from .train import load_model


@torch.no_grad()
def model_move(model, board: chess.Board, rng: np.random.Generator, temperature: float = 1.0, top_k: int = 8) -> chess.Move:
    p, _ = model(torch.from_numpy(encode_planes(board))[None])
    logits = p[0].numpy().astype(np.float64)
    mask = legal_mask(board)
    if not mask.any():  # only under-promotions are legal: rare
        return next(iter(board.legal_moves))
    logits[~mask] = -np.inf
    idx = np.argsort(-logits)[:top_k]
    idx = idx[np.isfinite(logits[idx])]
    w = np.exp((logits[idx] - logits[idx].max()) / temperature)
    return index_to_move(int(rng.choice(idx, p=w / w.sum())), board)


def play(model, engine: chess.engine.SimpleEngine, model_white: bool, rng: np.random.Generator, movetime: float) -> float:
    """Returns the model's score (1, 0.5, 0)."""
    b = chess.Board()
    while not b.is_game_over(claim_draw=True) and b.ply() < 300:
        if (b.turn == chess.WHITE) == model_white:
            b.push(model_move(model, b, rng))
        else:
            b.push(engine.play(b, chess.engine.Limit(time=movetime)).move)
    res = b.result(claim_draw=True)
    if res == "1/2-1/2" or res == "*":
        return 0.5
    return 1.0 if (res == "1-0") == model_white else 0.0


def mle_elo(results: list[tuple[int, float]]) -> float:
    """Maximum-likelihood rating from (opponent elo, score) pairs."""
    def nll(r: float) -> float:
        total = 0.0
        for opp, s in results:
            e = 1 / (1 + 10 ** ((opp - r) / 400))
            e = min(max(e, 1e-6), 1 - 1e-6)
            total -= s * math.log(e) + (1 - s) * math.log(1 - e)
        return total
    grid = np.arange(400, 3200, 5)
    return float(grid[int(np.argmin([nll(r) for r in grid]))])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--elos", type=int, nargs="+", default=[1350, 1600, 1850])
    ap.add_argument("--games", type=int, default=40, help="games per Elo level")
    ap.add_argument("--movetime", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    torch.set_num_threads(1)
    model = load_model(args.model)
    rng = np.random.default_rng(args.seed)
    results: list[tuple[int, float]] = []
    per_level = {}
    with chess.engine.SimpleEngine.popen_uci(shutil.which("stockfish")) as eng:
        for elo in args.elos:
            eng.configure({"UCI_LimitStrength": True, "UCI_Elo": elo, "Threads": 1, "Hash": 16})
            scores = [play(model, eng, g % 2 == 0, rng, args.movetime) for g in range(args.games)]
            per_level[elo] = {"games": len(scores), "score": float(np.mean(scores))}
            results += [(elo, s) for s in scores]
            print(f"vs Stockfish {elo}: {np.mean(scores):.2f} over {len(scores)} games", flush=True)
    out = {"model": args.model, "levels": per_level, "elo_estimate": mle_elo(results), "games": len(results),
           "movetime": args.movetime, "note": "Stockfish UCI_Elo scale (CCRL-calibrated), model samples T=1 top-8, no search"}
    print(json.dumps(out, indent=2))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()
