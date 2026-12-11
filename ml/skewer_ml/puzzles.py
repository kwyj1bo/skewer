"""Tactical-theme model trained on the Lichess puzzle database.

A puzzle is a position where the side to move has a tactic, labelled by
Lichess with themes such as fork, pin or backRankMate. We train a
multi-label classifier on those positions, on top of the trunk of a base
move-prediction network, with a 64-dimensional embedding layer in front of
the classifier.

Applied to a player's mistakes it answers two questions:
  * missed:  themes in the position before their mistake (what they failed to find);
  * allowed: themes in the position after it (what they let the opponent do).
The embeddings group similar mistakes (clustering) and power "similar
positions" search with pgvector.

    curl -s https://database.lichess.org/lichess_db_puzzle.csv.zst | zstd -dc \\
      | uv run python -m skewer_ml.puzzles etl --out data/puzzles.parquet --limit 600000
    uv run python -m skewer_ml.puzzles train --base runs/base-1500/model.pt
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
import zlib

import chess
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
import torch.nn.functional as F
from torch import nn

from .encoding import encode_board, planes_from_arrays
from .model import PolicyValueNet
from .train import device, load_model

# Motifs a player can miss or allow. Length/phase tags (short, middlegame...) are left out.
THEMES = [
    "fork", "pin", "skewer", "discoveredAttack", "doubleCheck", "hangingPiece", "trappedPiece",
    "backRankMate", "mateIn1", "mateIn2", "mate", "deflection", "attraction", "sacrifice", "clearance",
    "interference", "xRayAttack", "intermezzo", "capturingDefender", "exposedKing", "kingsideAttack",
    "promotion", "advancedPawn", "quietMove", "defensiveMove", "zugzwang",
]
EMBED_DIM = 64


# ---------- data ----------

def puzzle_rows(reader):
    for row in reader:
        try:
            b = chess.Board(row["FEN"])
            b.push(chess.Move.from_uci(row["Moves"].split()[0]))  # the opponent's move sets up the puzzle
        except (ValueError, KeyError):
            continue
        themes = set(row["Themes"].split())
        labels = 0
        for i, t in enumerate(THEMES):
            if t in themes:
                labels |= 1 << i
        if labels == 0:
            continue
        e = encode_board(b)
        split = 1 if zlib.crc32(row["PuzzleId"].encode()) % 20 == 0 else 0
        yield (*e.bitboards, e.castling, e.ep, labels, int(row["Rating"]), split, row["PuzzleId"])


def etl(out: str, limit: int) -> None:
    schema = pa.schema([(f"bb{i}", pa.uint64()) for i in range(12)] + [
        ("castling", pa.uint8()), ("ep", pa.int8()), ("labels", pa.uint32()), ("rating", pa.uint16()),
        ("split", pa.uint8()), ("id", pa.string())])
    reader = csv.DictReader(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8"))
    rows = []
    t0 = time.time()
    for r in puzzle_rows(reader):
        rows.append(r)
        if len(rows) >= limit:
            break
    cols = list(zip(*rows))
    table = pa.Table.from_arrays([pa.array(list(c) if f.type == pa.string() else np.array(c), type=f.type)
                                  for c, f in zip(cols, schema)], schema=schema)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    pq.write_table(table, out, compression="zstd")
    print(f"wrote {len(rows):,} puzzles in {time.time() - t0:.0f}s", file=sys.stderr)


def load_puzzles(path: str):
    t = pq.read_table(path)
    bbs = np.stack([t.column(f"bb{i}").to_numpy() for i in range(12)], 1).astype(np.uint64)
    labels = t.column("labels").to_numpy().astype(np.int64)
    y = ((labels[:, None] >> np.arange(len(THEMES))) & 1).astype(np.float32)
    return bbs, t.column("castling").to_numpy(), t.column("ep").to_numpy(), y, t.column("split").to_numpy()


# ---------- model ----------

class ThemeNet(nn.Module):
    """Trunk of a base network + embedding + multi-label theme classifier."""

    def __init__(self, base: PolicyValueNet, n_themes: int = len(THEMES)):
        super().__init__()
        self.stem, self.blocks = base.stem, base.blocks
        c = base.cfg.channels
        self.reduce = nn.Sequential(nn.Conv2d(c, 16, 1, bias=False), nn.BatchNorm2d(16), nn.ReLU(inplace=True), nn.Flatten())
        self.embed = nn.Sequential(nn.Linear(16 * 64 + c, 256), nn.ReLU(inplace=True), nn.Linear(256, EMBED_DIM))
        self.classify = nn.Linear(EMBED_DIM, n_themes)

    def embedding(self, x: torch.Tensor) -> torch.Tensor:
        h = self.blocks(self.stem(x))
        z = self.embed(torch.cat([self.reduce(h), h.mean(dim=(2, 3))], dim=1))
        return F.normalize(z, dim=1)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        z = self.embedding(x)
        return self.classify(z * 8.0), z  # scaled: unit vectors make small logits


def average_precision(scores: np.ndarray, y: np.ndarray) -> float:
    order = np.argsort(-scores)
    y = y[order]
    if y.sum() == 0:
        return float("nan")
    hits = np.cumsum(y)
    return float(np.sum(hits[y == 1] / (np.nonzero(y)[0] + 1)) / y.sum())


@torch.no_grad()
def predict(model: ThemeNet, bbs, cast, ep, dev, batch: int = 4096) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    probs, embs = [], []
    for at in range(0, len(bbs), batch):
        x = torch.from_numpy(planes_from_arrays(bbs[at: at + batch], cast[at: at + batch], ep[at: at + batch])).to(dev)
        logits, z = model(x)
        probs.append(torch.sigmoid(logits).cpu().numpy())
        embs.append(z.cpu().numpy())
    return np.concatenate(probs), np.concatenate(embs)


def evaluate(model: ThemeNet, data, dev) -> dict:
    bbs, cast, ep, y, split = data
    te = np.nonzero(split == 1)[0][:20000]
    probs, emb = predict(model, bbs[te], cast[te], ep[te], dev)
    yt = y[te]
    per_theme = {t: average_precision(probs[:, i], yt[:, i]) for i, t in enumerate(THEMES)}
    prevalence = {t: float(yt[:, i].mean()) for i, t in enumerate(THEMES)}
    valid = [v for v in per_theme.values() if not np.isnan(v)]
    # Retrieval: do the 10 nearest puzzles (cosine) share a motif with the query?
    q = emb[:2000]
    sims = q @ emb.T
    np.fill_diagonal(sims[:, :2000], -np.inf)
    nn10 = np.argsort(-sims, axis=1)[:, :10]
    share = (yt[:2000, None, :] * yt[nn10]).sum(-1) > 0
    rng = np.random.default_rng(0)
    rand = rng.integers(0, len(te), size=(2000, 10))
    share_rand = (yt[:2000, None, :] * yt[rand]).sum(-1) > 0
    return {"mAP": float(np.mean(valid)), "per_theme_ap": per_theme, "prevalence": prevalence,
            "mean_prevalence": float(np.mean(list(prevalence.values()))),
            "precision_at_10_shared_motif": float(share.mean()), "random_at_10_shared_motif": float(share_rand.mean()),
            "test_puzzles": len(te)}


def train(base_path: str, data_path: str, out: str, epochs: float, batch: int, lr: float, freeze_blocks: int, seed: int) -> dict:
    torch.manual_seed(seed)
    dev = device()
    base = load_model(base_path, "cpu")
    model = ThemeNet(base).to(dev)
    for p in model.stem.parameters():
        p.requires_grad = False
    for b in model.blocks[:freeze_blocks]:
        for p in b.parameters():
            p.requires_grad = False
    data = load_puzzles(data_path)
    bbs, cast, ep, y, split = data
    tr = np.nonzero(split == 0)[0]
    pos_weight = torch.tensor(np.clip((1 - y[tr].mean(0)) / np.maximum(y[tr].mean(0), 1e-4), 1, 20), device=dev)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=lr, weight_decay=1e-4)
    steps = int(len(tr) * epochs) // batch
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps)
    rng = np.random.default_rng(seed)
    t0 = time.time()
    model.train()
    for s in range(steps):
        idx = rng.choice(tr, size=batch, replace=False)
        x = torch.from_numpy(planes_from_arrays(bbs[idx], cast[idx], ep[idx])).to(dev)
        logits, _ = model(x)
        loss = F.binary_cross_entropy_with_logits(logits, torch.from_numpy(y[idx]).to(dev), pos_weight=pos_weight)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        sched.step()
        if (s + 1) % 200 == 0:
            print(f"step {s + 1}/{steps} loss {loss.item():.4f} {(time.time() - t0) / (s + 1) * 1000:.0f} ms/step", flush=True)
    metrics = evaluate(model, data, dev)
    metrics.update({"steps": steps, "seconds": round(time.time() - t0), "train_puzzles": len(tr), "base": base_path})
    os.makedirs(out, exist_ok=True)
    torch.save({"base_config": base.cfg.to_dict(), "state_dict": model.cpu().state_dict(), "themes": THEMES}, os.path.join(out, "model.pt"))
    with open(os.path.join(out, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)
    return metrics


def load_theme_model(path: str) -> ThemeNet:
    from .model import ModelConfig
    ck = torch.load(path, map_location="cpu", weights_only=False)
    m = ThemeNet(PolicyValueNet(ModelConfig(**ck["base_config"])))
    m.load_state_dict(ck["state_dict"])
    # Per-theme decision thresholds (see calibrate); 0.5 for an uncalibrated model.
    m.thresholds = np.array(ck.get("thresholds") or [0.5] * len(THEMES), dtype=np.float32)
    return m.eval()


def f1_thresholds(probs: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each theme, the threshold with the best F1 on labelled puzzles.

    Training with pos_weight raises every probability (rare themes are up-weighted
    up to 20x), so 0.5 marks far too many positions. F1 balances the two errors."""
    grid = np.linspace(0.05, 0.95, 91)
    best_t, best_f = np.full(probs.shape[1], 0.5, dtype=np.float32), np.zeros(probs.shape[1], dtype=np.float32)
    for i in range(probs.shape[1]):
        pos = y[:, i] > 0
        if pos.sum() < 10:
            continue
        for t in grid:
            pred = probs[:, i] >= t
            tp = float((pred & pos).sum())
            f = 2 * tp / max(float(pred.sum() + pos.sum()), 1.0)
            if f > best_f[i]:
                best_f[i], best_t[i] = f, t
    return best_t, best_f


def calibrate(model_path: str, data_path: str, n: int = 20000) -> dict:
    """Fits per-theme thresholds on the held-out split and stores them in the checkpoint."""
    model = load_theme_model(model_path)
    bbs, cast, ep, y, split = load_puzzles(data_path)
    te = np.nonzero(split == 1)[0][:n]
    dev = device()
    probs, _ = predict(model.to(dev), bbs[te], cast[te], ep[te], dev)
    t, f = f1_thresholds(probs, y[te])
    ck = torch.load(model_path, map_location="cpu", weights_only=False)
    ck["thresholds"] = [round(float(v), 2) for v in t]
    torch.save(ck, model_path)
    at_half = float((probs >= 0.5).mean())
    at_cal = float((probs >= t).mean())
    return {"thresholds": dict(zip(THEMES, ck["thresholds"])), "f1": dict(zip(THEMES, [round(float(v), 3) for v in f])),
            "macro_f1": round(float(f.mean()), 3), "flag_rate_at_0.5": round(at_half, 4), "flag_rate_calibrated": round(at_cal, 4),
            "label_rate": round(float((y[te] > 0).mean()), 4), "puzzles": len(te)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("etl")
    e.add_argument("--out", default="data/puzzles.parquet")
    e.add_argument("--limit", type=int, default=600_000)
    t = sub.add_parser("train")
    t.add_argument("--base", default="runs/base-1500/model.pt")
    t.add_argument("--data", default="data/puzzles.parquet")
    t.add_argument("--out", default="runs/themes")
    t.add_argument("--epochs", type=float, default=3)
    t.add_argument("--batch", type=int, default=512)
    t.add_argument("--lr", type=float, default=2e-3)
    t.add_argument("--freeze-blocks", type=int, default=2)
    t.add_argument("--seed", type=int, default=7)
    c = sub.add_parser("calibrate")
    c.add_argument("--model", default="models/themes-v1.pt")
    c.add_argument("--data", default="data/puzzles.parquet")
    a = ap.parse_args(argv)
    if a.cmd == "etl":
        etl(a.out, a.limit)
    elif a.cmd == "calibrate":
        print(json.dumps(calibrate(a.model, a.data), indent=2))
    else:
        m = train(a.base, a.data, a.out, a.epochs, a.batch, a.lr, a.freeze_blocks, a.seed)
        print(json.dumps({k: v for k, v in m.items() if k not in ("per_theme_ap", "prevalence")}, indent=2))


if __name__ == "__main__":
    main()
