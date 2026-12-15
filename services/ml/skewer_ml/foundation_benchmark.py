"""Bounded engineering checks on development validation games, never final games."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import platform
import resource
import time
from collections import deque
from pathlib import Path

import chess
import numpy as np
import onnxruntime as ort
import torch
from maia3.dataset import tokenize_board
from maia3.uci import Maia3UCIEngine

from .human_archive import load_snapshot
from .human_data import HumanPosition, positions
from .human_policy import MaiaPolicy, legal_indices, probabilities
from .maia_export import MaiaOnnxPolicy, export_policy
from .maia_foundation import FOUNDATIONS


def benchmark_foundations(checkpoints: Path, validation: Path, output: Path, artifacts: Path) -> dict:
    torch.set_num_threads(2)
    games = load_snapshot(validation)
    rows = positions(games)[:100]
    if not rows:
        raise ValueError("validation archive has no eligible positions")
    artifacts.mkdir(parents=True, exist_ok=True)
    report = {"dataset": str(validation), "datasetSha256": hashlib.sha256(validation.read_bytes()).hexdigest(),
              "selectedGameIds": sorted({row.game_id for row in rows}), "partition": "development validation only", "validationGames": len(games),
              "probabilityPositions": len(rows), "hardware": platform.machine(), "torch": torch.__version__,
              "onnxruntime": ort.__version__, "cpuThreads": 2,
              "timingLimit": "concurrent local workload, not isolated hardware performance", "models": {}}
    for name, foundation in FOUNDATIONS.items():
        print(f"engineering benchmark {name}", flush=True)
        checkpoint = checkpoints / f"{name}.pt"
        foundation.verify(checkpoint)
        policy = MaiaPolicy(str(checkpoint), model=name)
        metrics = {"checkpointBytes": checkpoint.stat().st_size, "checkpointSha256": foundation.sha256,
                   "parameters": sum(parameter.numel() for parameter in policy.model.parameters()),
                   "upstreamParity": upstream_parity(policy, rows[:8] + special_positions()),
                   "cpu": native_latency(policy, rows[:8], "cpu")}
        if torch.backends.mps.is_available():
            try:
                metrics["mps"] = native_latency(policy, rows[:8], "mps")
            except (RuntimeError, NotImplementedError) as error:
                metrics["mps"] = {"failure": str(error)}
            finally:
                policy.model.cpu()
                policy.cfg.device = "cpu"
                torch.mps.empty_cache()
        else:
            metrics["mps"] = {"available": False}
        destination = artifacts / f"{name}.onnx"
        try:
            started = time.perf_counter()
            metrics["onnx"] = export_policy(policy, str(destination), rows[:8] + special_positions())
            metrics["onnx"]["exportSeconds"] = time.perf_counter() - started
            deployed = MaiaOnnxPolicy(destination, policy)
            metrics["onnx"]["distribution"] = compare_distributions(policy.logits(rows), deployed.logits(rows))
            metrics["onnx"]["latency"] = onnx_latency(deployed, rows[:8])
            del deployed
            gc.collect()
            metrics["int8"] = quantized_benchmark(destination, policy, rows)
        except Exception as error:  # noqa: BLE001 -- retain unsupported export/runtime diagnostics.
            metrics["exportFailure"] = f"{type(error).__name__}: {error}"
        metrics["processPeakRssBytesCumulative"] = peak_rss_bytes()
        report["models"][name] = metrics
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
        del policy
        gc.collect()
    return report


def upstream_parity(policy: MaiaPolicy, rows: list[HumanPosition]) -> dict:
    engine = Maia3UCIEngine(policy.cfg)
    engine.model = policy.model
    engine.temperature = 0
    maximum, agreements = 0.0, 0
    for row in rows:
        replay = row.board.root()
        history = deque([tokenize_board(replay)], maxlen=policy.cfg.history)
        for move in row.board.move_stack:
            replay.push(move)
            history.append(tokenize_board(replay))
        engine.board, engine.history = row.board, history
        engine.self_elo, engine.oppo_elo = row.self_elo, row.opponent_elo
        selected, _ = engine.score_moves()
        with torch.no_grad():
            direct = engine.model(engine._tokens_from_history(history)[None],
                                  torch.tensor([row.self_elo]), torch.tensor([row.opponent_elo]))[0]
        expected = direct[0, legal_indices(row.board)].cpu().numpy()
        actual = policy.logits([row])[0]
        np.testing.assert_allclose(actual, expected, rtol=0, atol=0)
        maximum = max(maximum, float(np.max(np.abs(actual - expected))))
        agreements += selected == list(row.board.legal_moves)[int(actual.argmax())]
    if agreements != len(rows):
        raise ValueError("upstream move agreement failed")
    return {"positions": len(rows), "maxLegalLogitDifference": maximum, "top1Agreement": agreements / len(rows),
            "fixtures": "validation plus white/black promotions, castling, en passant"}


def native_latency(policy: MaiaPolicy, rows: list[HumanPosition], device: str) -> dict:
    policy.model.to(device).eval()
    inputs = tuple(tensor.to(device) for tensor in policy.inputs(rows))
    result = {}
    with torch.no_grad():
        for size in (1, len(rows)):
            batch = tuple(tensor[:size] for tensor in inputs)
            result[str(size)] = timed(lambda batch=batch: policy.model(*batch), device)
            result[str(size)]["positionsPerSecond"] = size * 1000 / result[str(size)]["medianMilliseconds"]
    result["scope"] = "model forward only, preencoded tensors, five repetitions after two warmups"
    return result


def onnx_latency(policy: MaiaOnnxPolicy, rows: list[HumanPosition]) -> dict:
    result = {}
    for size in (1, len(rows)):
        feeds = {name: tensor.cpu().numpy() for name, tensor in
                 zip(("tokens", "self_elos", "opponent_elos"), policy.encoder.inputs(rows[:size]), strict=True)}
        result[str(size)] = timed(lambda feeds=feeds: policy.session.run(["policy"], feeds), "cpu")
        result[str(size)]["positionsPerSecond"] = size * 1000 / result[str(size)]["medianMilliseconds"]
    result["scope"] = "ORT forward only, CPU provider, four threads"
    return result


def timed(operation, device: str) -> dict:
    def synchronize():
        if device == "mps":
            torch.mps.synchronize()
    for _ in range(2):
        operation()
    synchronize()
    elapsed = []
    for _ in range(5):
        synchronize()
        started = time.perf_counter()
        operation()
        synchronize()
        elapsed.append((time.perf_counter() - started) * 1000)
    return {"medianMilliseconds": float(np.median(elapsed)), "minMilliseconds": min(elapsed), "repetitions": 5}


def compare_distributions(native, other) -> dict:
    maximum, variation, agreement = 0.0, [], 0
    for expected, actual in zip(native, other, strict=True):
        a, b = probabilities(expected), probabilities(actual)
        maximum = max(maximum, float(np.max(np.abs(a - b))))
        variation.append(float(np.abs(a - b).sum() / 2))
        agreement += int(a.argmax() == b.argmax())
    return {"positions": len(native), "maxProbabilityDifference": maximum,
            "meanTotalVariation": float(np.mean(variation)), "top1Agreement": agreement / len(native)}


def quantized_benchmark(source: Path, policy: MaiaPolicy, rows: list[HumanPosition]) -> dict:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    destination = source.with_name(source.stem + "-int8.onnx")
    started = time.perf_counter()
    try:
        quantize_dynamic(str(source), str(destination), weight_type=QuantType.QInt8)
        deployed = MaiaOnnxPolicy(destination, policy)
        return {"format": "onnx-dynamic-int8", "bytes": destination.stat().st_size,
                "quantizationSeconds": time.perf_counter() - started,
                "distribution": compare_distributions(policy.logits(rows), deployed.logits(rows)),
                "latency": onnx_latency(deployed, rows[:8]), "adopted": False,
                "scope": "engineering diagnostic only, no final test or browser verification"}
    except Exception as error:  # noqa: BLE001 -- retain unsupported export/runtime diagnostics.
        return {"failure": f"{type(error).__name__}: {error}", "adopted": False,
                "bytes": destination.stat().st_size if destination.exists() else None}


def special_positions() -> list[HumanPosition]:
    fens = ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "4k3/8/8/8/8/8/p7/4K3 b - - 0 1",
            "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
    result = []
    for fen in fens:
        board = chess.Board(fen)
        result.append(HumanPosition(-1, 1, board, next(iter(board.legal_moves)), 1800, 2000, "endgame", None))
    return result


def peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if platform.system() == "Darwin" else value * 1024)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results/personalization-foundations.json"))
    parser.add_argument("--artifacts", type=Path, default=Path("runs/personalization/foundations"))
    args = parser.parse_args()
    benchmark_foundations(args.checkpoints, args.validation, args.output, args.artifacts)


if __name__ == "__main__":
    main()
