"""Loads band Parquet shards into memory and serves decoded training batches."""

from __future__ import annotations

import glob
import queue
import threading
from dataclasses import dataclass

import numpy as np
import pyarrow.parquet as pq
import torch

from .encoding import planes_from_arrays

COLUMNS = [f"bb{i}" for i in range(12)] + ["castling", "ep", "move", "result", "elo", "ply", "clock", "split", "game"]


@dataclass
class Positions:
    bitboards: np.ndarray  # uint64 [N, 12]
    castling: np.ndarray
    ep: np.ndarray
    move: np.ndarray  # int64 [N]
    wdl: np.ndarray  # int64 [N]: 0 loss, 1 draw, 2 win (mover's view)
    elo: np.ndarray
    ply: np.ndarray
    clock: np.ndarray
    game: np.ndarray

    def __len__(self) -> int:
        return len(self.move)

    def take(self, idx: np.ndarray) -> Positions:
        return Positions(*(getattr(self, f)[idx] for f in self.__dataclass_fields__))

    def batch(self, idx: np.ndarray, device: torch.device) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        x = planes_from_arrays(self.bitboards[idx], self.castling[idx], self.ep[idx])
        return (torch.from_numpy(x).to(device, non_blocking=True), torch.from_numpy(self.move[idx]).to(device),
                torch.from_numpy(self.wdl[idx]).to(device))


def load(paths: list[str] | str, split: int | None = None, limit: int | None = None) -> Positions:
    files = sorted(glob.glob(paths)) if isinstance(paths, str) else paths
    if not files:
        raise FileNotFoundError(f"no parquet files at {paths}")
    tables = [pq.read_table(f, columns=COLUMNS) for f in files]
    cols = {c: np.concatenate([t.column(c).to_numpy() for t in tables]) for c in COLUMNS}
    keep = np.ones(len(cols["move"]), dtype=bool) if split is None else cols["split"] == split
    idx = np.nonzero(keep)[0]
    if limit is not None:
        idx = idx[:limit]
    bbs = np.stack([cols[f"bb{i}"][idx] for i in range(12)], axis=1).astype(np.uint64)
    return Positions(
        bitboards=bbs, castling=cols["castling"][idx].astype(np.uint8), ep=cols["ep"][idx].astype(np.int8),
        move=cols["move"][idx].astype(np.int64), wdl=(cols["result"][idx].astype(np.int64) + 1),
        elo=cols["elo"][idx].astype(np.int32), ply=cols["ply"][idx].astype(np.int32),
        clock=cols["clock"][idx].astype(np.int32), game=cols["game"][idx].astype(np.uint32),
    )


def batches(pos: Positions, batch_size: int, device: torch.device, seed: int, epochs: float, prefetch: int = 4):
    """Shuffled batches decoded on a background thread, so the GPU is not waiting on numpy."""
    rng = np.random.default_rng(seed)
    total = int(len(pos) * epochs) // batch_size
    q: queue.Queue = queue.Queue(maxsize=prefetch)

    def producer():
        order = rng.permutation(len(pos))
        at = 0
        for _ in range(total):
            if at + batch_size > len(order):
                order, at = rng.permutation(len(pos)), 0
            q.put(pos.batch(order[at: at + batch_size], device))
            at += batch_size
        q.put(None)

    threading.Thread(target=producer, daemon=True).start()
    while (item := q.get()) is not None:
        yield item
