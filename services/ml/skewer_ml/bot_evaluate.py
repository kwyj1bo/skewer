"""Evaluate personal bots without retaining full-dataset logits or legal masks."""

import numpy as np
import onnxruntime as ort
import torch
import torch.nn.functional as F

from .data import Positions
from .encoding import planes_from_arrays
from .evaluate import legal_masks
from .model import PolicyValueNet


@torch.no_grad()
def masked_logits(model: PolicyValueNet, pos: Positions, masks: np.ndarray) -> torch.Tensor:
    model.eval()
    out = []
    for at in range(0, len(pos), 1024):
        sl = slice(at, at + 1024)
        x = torch.from_numpy(planes_from_arrays(pos.bitboards[sl], pos.castling[sl], pos.ep[sl]))
        p, _ = model(x)
        out.append(p.masked_fill(~torch.from_numpy(masks[sl]), float("-inf")))
    return torch.cat(out)


def move_metrics(logits: torch.Tensor, y: np.ndarray, temperature: float = 1.0) -> dict:
    yt = torch.from_numpy(y)
    top3 = logits.topk(3, dim=1).indices
    nll = F.cross_entropy(logits / temperature, yt).item()
    return {"top1": float((top3[:, 0] == yt).float().mean()), "top3": float((top3 == yt[:, None]).any(1).float().mean()),
            "nll": nll}


def evaluate_positions(model: PolicyValueNet, pos: Positions, temperatures=(1.0,)) -> list[dict]:
    """Aggregate move metrics over every position with bounded inference batches."""
    if not len(pos):
        raise ValueError("cannot evaluate an empty dataset")
    totals = [{"top1": 0.0, "top3": 0.0, "nll": 0.0} for _ in temperatures]
    for at in range(0, len(pos), 512):
        chunk = pos.take(np.arange(at, min(at + 512, len(pos))))
        masks, _ = legal_masks(chunk)
        logits = masked_logits(model, chunk, masks)
        for total, temperature in zip(totals, temperatures, strict=True):
            metrics = move_metrics(logits, chunk.move, temperature)
            for key in total:
                total[key] += metrics[key] * len(chunk)
    return [{key: value / len(pos) for key, value in total.items()} for total in totals]


def evaluate_onnx(model: str | bytes, pos: Positions, temperature: float = 1.0, *, batch_size: int = 512) -> dict:
    """Evaluate the deployed ONNX bytes on every supplied held-out position."""
    if not len(pos):
        raise ValueError("cannot evaluate an empty dataset")
    if batch_size <= 0 or not np.isfinite(temperature) or temperature <= 0:
        raise ValueError("batch_size and temperature must be positive")
    session = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    totals = {"top1": 0.0, "top3": 0.0, "nll": 0.0}
    for at in range(0, len(pos), batch_size):
        chunk = pos.take(np.arange(at, min(at + batch_size, len(pos))))
        planes = planes_from_arrays(chunk.bitboards, chunk.castling, chunk.ep)
        logits = torch.from_numpy(session.run(None, {"planes": planes})[0])
        masks, _ = legal_masks(chunk)
        logits = logits.masked_fill(~torch.from_numpy(masks), float("-inf"))
        metrics = move_metrics(logits, chunk.move, temperature)
        for key in totals:
            totals[key] += metrics[key] * len(chunk)
    return {**{key: value / len(pos) for key, value in totals.items()}, "positions": len(pos)}
