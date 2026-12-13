"""Trains a base move-prediction network for one rating band.

    uv run python -m skewer_ml.train --band 1500

Writes runs/base-<band>/{model.pt, metrics.json}. The run is seeded, and
the train/val/test split is by game, so the numbers are reproducible.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time

import numpy as np
import torch
import torch.nn.functional as F

from .data import Positions, batches, load
from .model import ModelConfig, PolicyValueNet, count_params


def device() -> torch.device:
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


@torch.no_grad()
def evaluate(model: PolicyValueNet, pos: Positions, dev: torch.device, batch: int = 2048) -> dict:
    """Move-match and outcome metrics on a held-out set (no legal-move mask; see evaluate.py for masked)."""
    model.eval()
    n = len(pos)
    top1 = top3 = 0
    nll = vloss = 0.0
    for at in range(0, n, batch):
        idx = np.arange(at, min(n, at + batch))
        x, y, v = pos.batch(idx, dev)
        p, vl = model(x)
        nll += F.cross_entropy(p, y, reduction="sum").item()
        vloss += F.cross_entropy(vl, v, reduction="sum").item()
        t3 = p.topk(3, dim=1).indices
        top1 += (t3[:, 0] == y).sum().item()
        top3 += (t3 == y[:, None]).any(dim=1).sum().item()
    model.train()
    return {"top1": top1 / n, "top3": top3 / n, "policy_nll": nll / n, "value_nll": vloss / n, "positions": n}


def save(model: PolicyValueNet, path: str, extra: dict) -> None:
    torch.save({"config": model.cfg.to_dict(), "state_dict": model.state_dict(), **extra}, path)


def load_model(path: str, dev: torch.device | str = "cpu") -> PolicyValueNet:
    ck = torch.load(path, map_location=dev, weights_only=False)
    m = PolicyValueNet(ModelConfig(**ck["config"]))
    m.load_state_dict(ck["state_dict"])
    return m.to(dev).eval()


def train(model: PolicyValueNet, train_pos: Positions, val_pos: Positions, *, epochs: float, batch: int, lr: float,
          value_weight: float, seed: int, out: str, log_every: int = 200, eval_every: int = 1000,
          weight_decay: float = 1e-4, warmup: int = 300) -> dict:
    dev = next(model.parameters()).device
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    total = max(1, int(len(train_pos) * epochs) // batch)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / warmup) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / total))))
    best = {"top1": -1.0}
    history = []
    t0 = time.time()
    run_p = run_v = 0.0
    model.train()
    for step, (x, y, v) in enumerate(batches(train_pos, batch, dev, seed, epochs), start=1):
        p, vl = model(x)
        lp, lv = F.cross_entropy(p, y), F.cross_entropy(vl, v)
        loss = lp + value_weight * lv
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
        opt.step()
        sched.step()
        run_p += lp.item() if step % 50 == 0 else 0.0
        run_v += lv.item() if step % 50 == 0 else 0.0
        if step % log_every == 0:
            k = log_every // 50
            print(f"step {step}/{total} policy {run_p / k:.3f} value {run_v / k:.3f} lr {sched.get_last_lr()[0]:.2e} "
                  f"{(time.time() - t0) / step * 1000:.0f} ms/step", flush=True)
            run_p = run_v = 0.0
        if step % eval_every == 0 or step == total:
            m = evaluate(model, val_pos, dev)
            m["step"] = step
            history.append(m)
            print(f"  val top1 {m['top1']:.4f} top3 {m['top3']:.4f} nll {m['policy_nll']:.3f} value {m['value_nll']:.3f}", flush=True)
            if m["top1"] > best["top1"]:
                best = m
                save(model, os.path.join(out, "model.pt"), {"val": m})
    return {"best_val": best, "history": history, "steps": total, "seconds": round(time.time() - t0)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--band", required=True)
    ap.add_argument("--data", default="data/bands")
    ap.add_argument("--out", default=None)
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--value-weight", type=float, default=0.5)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--channels", type=int, default=64)
    ap.add_argument("--val-size", type=int, default=100_000)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    out = args.out or f"runs/base-{args.band}"
    os.makedirs(out, exist_ok=True)
    files = f"{args.data}/{args.band}/*.parquet"
    train_pos = load(files, split=0)
    val_pos = load(files, split=1, limit=args.val_size)
    dev = device()
    model = PolicyValueNet(ModelConfig(args.blocks, args.channels)).to(dev)
    print(f"band {args.band}: {len(train_pos):,} train / {len(val_pos):,} val positions, "
          f"{count_params(model):,} params on {dev}", flush=True)
    result = train(model, train_pos, val_pos, epochs=args.epochs, batch=args.batch, lr=args.lr,
                   value_weight=args.value_weight, seed=args.seed, out=out)
    result.update({"band": args.band, "train_positions": len(train_pos), "args": vars(args),
                   "params": count_params(model), "device": str(dev), "torch": torch.__version__})
    with open(os.path.join(out, "metrics.json"), "w") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result["best_val"], indent=2))


if __name__ == "__main__":
    main()
