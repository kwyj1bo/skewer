"""Exports a trained model to ONNX, quantizes it to int8 and checks the cost.

    uv run python -m skewer_ml.export --run runs/base-1500 --name base-1500

Static int8 quantization (QDQ, per-channel weights) is calibrated on
validation positions. The script measures what it costs: file size,
CPU latency for one position, and how often the int8 model's top move
agrees with the float model. Results go to <run>/export.json and the
model registry (models/registry.json).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import time
from datetime import UTC, datetime

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static
from onnxruntime.quantization.shape_inference import quant_pre_process

from .data import load
from .encoding import N_PLANES, planes_from_arrays
from .train import load_model

REGISTRY = "models/registry.json"


class Reader(CalibrationDataReader):
    def __init__(self, planes: np.ndarray, batch: int = 64):
        self.batches = iter([planes[i: i + batch] for i in range(0, len(planes), batch)])

    def get_next(self):
        b = next(self.batches, None)
        return None if b is None else {"planes": b}


def export_onnx(model: torch.nn.Module, path: str) -> None:
    model = model.cpu().eval()
    dummy = torch.zeros(1, N_PLANES, 8, 8)
    torch.onnx.export(model, (dummy,), path, input_names=["planes"], output_names=["policy", "wdl"],
                      dynamic_axes={"planes": {0: "batch"}, "policy": {0: "batch"}, "wdl": {0: "batch"}},
                      opset_version=17, dynamo=False)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def latency_ms(path: str, x: np.ndarray, runs: int = 200) -> float:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    s = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
    for _ in range(20):
        s.run(None, {"planes": x[:1]})
    t = time.perf_counter()
    for i in range(runs):
        s.run(None, {"planes": x[i % len(x): i % len(x) + 1]})
    return (time.perf_counter() - t) / runs * 1000


def top1(path: str, x: np.ndarray) -> np.ndarray:
    s = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    return np.concatenate([s.run(None, {"planes": x[i: i + 512]})[0].argmax(1) for i in range(0, len(x), 512)])


def register(entry: dict) -> None:
    os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
    reg = {"models": []}
    if os.path.exists(REGISTRY):
        with open(REGISTRY) as f:
            reg = json.load(f)
    reg["models"] = [m for m in reg["models"] if m["name"] != entry["name"]] + [entry]
    reg["models"].sort(key=lambda m: m["name"])
    with open(REGISTRY, "w") as f:
        json.dump(reg, f, indent=2)


def to_int8(model: torch.nn.Module, calib_x: np.ndarray, test_x: np.ndarray, test_y: np.ndarray | None,
            out_dir: str, name: str) -> tuple[str, dict]:
    """Exports fp32 ONNX, quantizes to int8 with calibration data, and measures the cost."""
    fp32 = os.path.join(out_dir, f"{name}.fp32.onnx")
    pre = os.path.join(out_dir, f"{name}.pre.onnx")
    int8 = os.path.join(out_dir, f"{name}.int8.onnx")
    os.makedirs(out_dir, exist_ok=True)
    export_onnx(model, fp32)
    quant_pre_process(fp32, pre)
    quantize_static(pre, int8, Reader(calib_x), quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QInt8, weight_type=QuantType.QInt8)
    os.remove(pre)
    a, b = top1(fp32, test_x), top1(int8, test_x)
    report = {
        "name": name,
        "fp32_bytes": os.path.getsize(fp32), "int8_bytes": os.path.getsize(int8),
        "fp32_ms": round(latency_ms(fp32, test_x), 3), "int8_ms": round(latency_ms(int8, test_x), 3),
        "int8_top1_agreement": float(np.mean(a == b)), "checked_positions": len(test_x),
    }
    if test_y is not None:
        report["fp32_move_match"] = float(np.mean(a == test_y))
        report["int8_move_match"] = float(np.mean(b == test_y))
    return int8, report


def export(run: str, name: str, data_glob: str, out_dir: str, publish: str | None, calib: int = 2048) -> dict:
    model = load_model(os.path.join(run, "model.pt"))
    pos = load(data_glob, split=1, limit=calib + 4000)
    x = planes_from_arrays(pos.bitboards, pos.castling, pos.ep)
    int8, report = to_int8(model, x[:calib], x[calib:], pos.move[calib:], out_dir, name)
    with open(os.path.join(run, "export.json"), "w") as f:
        json.dump(report, f, indent=2)
    if publish:
        os.makedirs(publish, exist_ok=True)
        shutil.copy(int8, os.path.join(publish, f"{name}.onnx"))
    mp = os.path.join(run, "metrics.json")
    metrics = {}
    if os.path.exists(mp):
        with open(mp) as f:
            metrics = json.load(f)
    register({
        "name": name, "file": f"{name}.onnx", "sha256": sha256(int8), "bytes": report["int8_bytes"],
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": model.cfg.to_dict(), "train_positions": metrics.get("train_positions"),
        "val": metrics.get("best_val"), "export": report,
    })
    return report


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--data", required=True, help="parquet glob for calibration, e.g. data/bands/1500/*.parquet")
    ap.add_argument("--out", default="runs/onnx")
    ap.add_argument("--publish", default="../../apps/web/public/models")
    args = ap.parse_args(argv)
    print(json.dumps(export(args.run, args.name, args.data, args.out, args.publish), indent=2))


if __name__ == "__main__":
    main()
