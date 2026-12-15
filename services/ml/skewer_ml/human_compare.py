"""Compare all four model variants on one reproducible chronological test partition."""

import argparse
import hashlib
import json
import os
import platform
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import torch

from .human_archive import load_snapshot, save_snapshot
from .human_benchmark import evaluate
from .human_data import chronological_split, load_games, manifest, positions
from .human_policy import MaiaPolicy, ResNetPolicy
from .human_quality import evaluate_quality
from .maia_experiment import personalize
from .maia_export import MaiaOnnxPolicy
from .maia_training import TrainingConfig
from .resnet_comparison import personalize_resnet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--players", type=int, nargs="+", required=True)
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--time-class", default="blitz")
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--strategy", choices=["head", "last2", "full"], default="last2")
    parser.add_argument("--engine-positions", type=int, default=32)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--snapshots", type=Path, default=Path("runs/maia3/datasets"))
    args = parser.parse_args()
    if args.games < 10 or args.engine_positions < 0:
        parser.error("invalid game or engine sample size")
    torch.set_num_threads(4)
    checkpoint_sha = hashlib.sha256(Path(args.checkpoint).read_bytes()).hexdigest()
    output = {"hardware": platform.platform(), "torch": torch.__version__, "seed": 7,
              "checkpointSha256": checkpoint_sha, "strategy": args.strategy, "epochs": args.epochs,
              "requestedGames": args.games, "players": []}
    config = TrainingConfig(strategy=args.strategy, epochs=args.epochs)
    for player_id in args.players:
        snapshot = args.snapshots / f"{player_id}-{args.time_class}-{args.games}.json"
        if snapshot.exists():
            games = load_snapshot(snapshot)
        else:
            with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                games = load_games(conn, player_id, args.time_class)[-args.games:]
            save_snapshot(snapshot, games)
        train_games, val_games, test_games = chronological_split(games)
        train, validation, test = positions(train_games), positions(val_games), positions(test_games)
        familiar = {row.key for row in train}
        rating = sum(g.self_elo for g in train_games) / len(train_games)
        band = "1100" if rating < 1450 else "1500" if rating < 1850 else "1900"
        base_path = f"models/base-{band}.pt"
        models = {"resnet_base": evaluate(ResNetPolicy(base_path), test, familiar)}
        adapted, resnet_policy = personalize_resnet(base_path, train, validation, test, familiar)
        models["resnet_personal"] = adapted
        base = MaiaPolicy(args.checkpoint)
        models["maia3_base"] = evaluate(base, test, familiar)
        folder = Path(f"runs/maia3/{player_id}-{args.strategy}-{args.games}")
        cache = folder / "metrics.json"
        personal = json.loads(cache.read_text()) if cache.exists() else None
        expected = {"train": manifest(train_games), "validation": manifest(val_games), "test": manifest(test_games)}
        if (personal is None or personal.get("partitions") != expected or personal.get("config") != asdict(config)
                or personal.get("checkpointSha256") != checkpoint_sha):
            personal = personalize(base, games, folder, config)
        selected = MaiaPolicy(str(folder / "personal.pt"))
        personal["checkpointSha256"] = checkpoint_sha
        deployed = MaiaOnnxPolicy(folder / "personal.onnx", selected)
        personal["test"] = {"base": models["maia3_base"], "selected": evaluate(selected, test, familiar, personal["temperature"]),
                            "deployed": evaluate(deployed, test, familiar, personal["temperature"])}
        if args.engine_positions:
            models["resnet_base"]["quality"] = evaluate_quality(ResNetPolicy(base_path), test, args.engine_positions)
            adapted["quality"] = evaluate_quality(resnet_policy, test, args.engine_positions, adapted["temperature"])
            models["maia3_base"]["quality"] = evaluate_quality(MaiaPolicy(args.checkpoint), test, args.engine_positions)
            personal["quality"] = evaluate_quality(deployed, test, args.engine_positions, personal["temperature"])
        models["maia3_personal"] = personal
        audit = {"maia3DeclaredTrainingEnd": "2025-07-31", "resnetDocumentedTrainingEnd": "2026-11-30",
                 "testGamesAfterMaiaTraining": sum(g.played_at >= datetime(2025, 8, 1, tzinfo=UTC) for g in test_games),
                 "testGamesAfterResnetTraining": sum(g.played_at >= datetime(2026, 12, 1, tzinfo=UTC) for g in test_games),
                 "note": "Chronological fine-tuning holdouts do not by themselves exclude overlap with base-model pretraining."}
        output["players"].append({"playerId": player_id, "ratingMean": rating, "timeClass": args.time_class,
                                  "pretrainingAudit": audit,
                                  "partitions": expected, "models": models})
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n")
        print(player_id, "base", models["maia3_base"]["top1"], "personal", personal["test"]["deployed"]["top1"], flush=True)


if __name__ == "__main__":
    main()
