"""Bounded, reproducible Maia personalization experiments on stored public games."""

import argparse
import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path

import psycopg
import torch

from .human_benchmark import evaluate
from .human_data import chronological_split, load_games, manifest, positions
from .human_policy import MaiaPolicy
from .maia_export import MaiaOnnxPolicy, export_policy
from .maia_training import TrainingConfig, fit_temperature, train_personal


def personalize(policy, games, out: Path, config: TrainingConfig, progress=lambda value: None):
    train_games, val_games, test_games = chronological_split(games)
    train, validation, test = positions(train_games), positions(val_games), positions(test_games)
    if min(len(train), len(validation), len(test)) < 50:
        raise ValueError("each partition needs at least 50 eligible human moves")
    familiar = {row.key for row in train}
    base_test = evaluate(policy, test, familiar)
    metrics = train_personal(policy, train, validation, config, progress)
    temperature = fit_temperature(policy, validation)
    out.mkdir(parents=True, exist_ok=True)
    torch.save({"model_state_dict": policy.model.cpu().state_dict()}, out / "personal.pt")
    policy.cfg.device = "cpu"
    progress({"stage": "export", "completed": 0, "total": 1})
    export = export_policy(policy, str(out / "personal.onnx"), validation[:128])
    result = {**metrics, "modelFamily": "maia3", "base_model": "maia3-5m", "temperature": temperature,
              "checkpointSha256": hashlib.sha256(Path(policy.cfg.checkpoint_path).read_bytes()).hexdigest(),
              "games": len(games), "train_positions": len(train), "val_positions": len(validation),
              "test_positions": len(test), "loaded_positions": len(train) + len(validation) + len(test),
              "train_games": len(train_games), "val_games": len(val_games), "test_games": len(test_games),
              "split": "chronological-70-15-15-deduplicated", "config": asdict(config),
              "partitions": {"train": manifest(train_games), "validation": manifest(val_games), "test": manifest(test_games)},
              "conditioning": {"selfElo": round(sum(g.self_elo for g in train_games) / len(train_games)),
                               "opponentElo": round(sum(g.opponent_elo for g in train_games) / len(train_games)),
                               "timeInfo": False, "history": 8},
              "test": {"base": base_test, "selected": evaluate(policy, test, familiar, temperature),
                       "deployed": evaluate(MaiaOnnxPolicy(out / "personal.onnx", policy), test, familiar, temperature)},
              "export": export}
    (out / "metrics.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=int, required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--time-class", default="blitz")
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--strategy", choices=["head", "last2", "full"], default="last2")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.games < 10:
        parser.error("at least 10 games are required")
    torch.set_num_threads(4)
    with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        games = load_games(conn, args.player, args.time_class)[-args.games:]
    metrics = personalize(MaiaPolicy(args.checkpoint), games, args.out,
                          TrainingConfig(strategy=args.strategy, epochs=args.epochs))
    print(json.dumps({"personal": metrics["personal"], "baseNll": metrics["base"]["nll"],
                      "tunedNll": metrics["tuned"]["nll"], "testNll": metrics["test"]["deployed"]["nll"]}))


if __name__ == "__main__":
    main()
