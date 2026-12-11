"""Evaluates the band models on held-out test games.

    uv run python -m skewer_ml.evaluate --bands 1100 1500 1900 --sample 5000

Reports, per test band:
  * move-match (top-1, top-3) of every band model, legal moves only;
  * baselines: a uniformly random legal move, and Stockfish's best move at a
    fixed depth (an engine is a poor model of human play: that is the point);
  * the value head's calibration: WDL log loss against always predicting the
    band's average outcome, and expected calibration error (ECE) of the
    predicted score.
Writes runs/eval.json and prints a Markdown table for docs/results.md.
"""

from __future__ import annotations

import argparse
import itertools
import json
import shutil

import chess
import chess.engine
import numpy as np
import torch

from .data import Positions, load
from .encoding import N_MOVES, PIECE_ORDER, planes_from_arrays
from .train import load_model


def decode_board(bitboards: np.ndarray, castling: int, ep: int) -> chess.Board:
    """Rebuilds the position in the mover's frame (the mover is White)."""
    b = chess.Board(None)
    for i, pt in enumerate(PIECE_ORDER):
        for color, off in ((chess.WHITE, 0), (chess.BLACK, 6)):
            bb = int(bitboards[off + i])
            for sq in chess.scan_forward(bb):
                b.set_piece_at(sq, chess.Piece(pt, color))
    rights = 0
    for bit, sq in ((1, chess.H1), (2, chess.A1), (4, chess.H8), (8, chess.A8)):
        if castling & bit:
            rights |= chess.BB_SQUARES[sq]
    b.castling_rights = rights
    b.ep_square = ep if ep >= 0 else None
    b.turn = chess.WHITE
    return b


def legal_masks(pos: Positions) -> tuple[np.ndarray, list[chess.Board]]:
    masks = np.zeros((len(pos), N_MOVES), dtype=bool)
    boards = []
    for i in range(len(pos)):
        b = decode_board(pos.bitboards[i], int(pos.castling[i]), int(pos.ep[i]))
        boards.append(b)
        for mv in b.legal_moves:
            if mv.promotion in (None, chess.QUEEN):
                masks[i, mv.from_square * 64 + mv.to_square] = True
    return masks, boards


@torch.no_grad()
def predict(model, pos: Positions, masks: np.ndarray, batch: int = 2048) -> tuple[np.ndarray, np.ndarray]:
    """Masked policy logits' top-3 indices and WDL probabilities."""
    tops, wdls = [], []
    for at in range(0, len(pos), batch):
        sl = slice(at, at + batch)
        x = torch.from_numpy(planes_from_arrays(pos.bitboards[sl], pos.castling[sl], pos.ep[sl]))
        p, v = model(x)
        p = p.masked_fill(~torch.from_numpy(masks[sl]), float("-inf"))
        tops.append(p.topk(3, dim=1).indices.numpy())
        wdls.append(torch.softmax(v, dim=1).numpy())
    return np.concatenate(tops), np.concatenate(wdls)


def ece(pred_score: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for lo, hi in itertools.pairwise(edges):
        m = (pred_score >= lo) & (pred_score < hi if hi < 1 else pred_score <= hi)
        if m.any():
            total += m.mean() * abs(pred_score[m].mean() - actual[m].mean())
    return float(total)


def stockfish_match(boards: list[chess.Board], moves: np.ndarray, depth: int) -> float | None:
    path = shutil.which("stockfish")
    if not path:
        return None
    hits = 0
    with chess.engine.SimpleEngine.popen_uci(path) as eng:
        eng.configure({"Threads": 1, "Hash": 32})
        for b, y in zip(boards, moves):
            mv = eng.play(b, chess.engine.Limit(depth=depth)).move
            if mv is not None and mv.from_square * 64 + mv.to_square == int(y):
                hits += 1
    return hits / len(boards)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bands", nargs="+", default=["1100", "1500", "1900"])
    ap.add_argument("--data", default="data/bands")
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--sample", type=int, default=20_000)
    ap.add_argument("--sf-sample", type=int, default=2_000)
    ap.add_argument("--sf-depth", type=int, default=10)
    ap.add_argument("--min-ply", type=int, default=0, help="ignore early plies (book moves) when > 0")
    args = ap.parse_args(argv)

    torch.set_num_threads(8)
    models = {b: load_model(f"{args.runs}/base-{b}/model.pt") for b in args.bands}
    result: dict = {"bands": args.bands, "sample": args.sample, "sf_depth": args.sf_depth, "per_band": {}}
    for tb in args.bands:
        pos = load(f"{args.data}/{tb}/*.parquet", split=2)
        rng = np.random.default_rng(0)
        idx = np.nonzero(pos.ply >= args.min_ply)[0]
        idx = np.sort(rng.choice(idx, size=min(args.sample, len(idx)), replace=False))
        pos = pos.take(idx)
        masks, boards = legal_masks(pos)
        row: dict = {"positions": len(pos), "random_legal_top1": float(np.mean(1.0 / masks.sum(1))), "models": {}}
        actual = (pos.wdl.astype(float)) / 2.0  # 0, 0.5, 1
        base = np.bincount(pos.wdl, minlength=3) / len(pos)
        row["value_baseline_logloss"] = float(-np.mean(np.log(base[pos.wdl])))
        for mb, model in models.items():
            top, wdl = predict(model, pos, masks)
            score = wdl[:, 2] + 0.5 * wdl[:, 1]
            row["models"][mb] = {
                "top1": float(np.mean(top[:, 0] == pos.move)),
                "top3": float(np.mean((top == pos.move[:, None]).any(1))),
                "value_logloss": float(-np.mean(np.log(wdl[np.arange(len(pos)), pos.wdl] + 1e-9))),
                "value_ece": ece(score, actual),
            }
        sf_n = min(args.sf_sample, len(pos))
        row["stockfish_top1"] = stockfish_match(boards[:sf_n], pos.move[:sf_n], args.sf_depth)
        row["stockfish_positions"] = sf_n
        result["per_band"][tb] = row
        print(f"test band {tb}: " + ", ".join(f"{mb} {r['top1']:.3f}" for mb, r in row["models"].items())
              + f" | stockfish {row['stockfish_top1']} | random {row['random_legal_top1']:.3f}", flush=True)
    with open(f"{args.runs}/eval.json", "w") as f:
        json.dump(result, f, indent=2)
    print(markdown(result))


def markdown(r: dict) -> str:
    bands = r["bands"]
    lines = ["| Test band | " + " | ".join(f"Model {b}" for b in bands) + f" | Stockfish d{r['sf_depth']} | Random legal |",
             "|---|" + "---|" * (len(bands) + 2)]
    for tb in bands:
        row = r["per_band"][tb]
        cells = []
        for mb in bands:
            v = row["models"][mb]["top1"]
            cells.append(f"**{v:.1%}**" if mb == tb else f"{v:.1%}")
        sf = row["stockfish_top1"]
        lines.append(f"| {tb} | " + " | ".join(cells) + f" | {sf:.1%} | {row['random_legal_top1']:.1%} |"
                     if sf is not None else f"| {tb} | " + " | ".join(cells) + f" | n/a | {row['random_legal_top1']:.1%} |")
    lines += ["", "| Test band | Value log loss (own model) | Baseline (band average) | ECE of predicted score |", "|---|---|---|---|"]
    for tb in bands:
        row = r["per_band"][tb]
        m = row["models"][tb]
        lines.append(f"| {tb} | {m['value_logloss']:.3f} | {row['value_baseline_logloss']:.3f} | {m['value_ece']:.3f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
