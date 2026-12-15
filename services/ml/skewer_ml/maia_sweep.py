"""Measure data-size effects while keeping the validation and future test games fixed."""

import argparse
import json
import os
from pathlib import Path

import psycopg
import torch

from .human_archive import load_snapshot, save_snapshot
from .human_benchmark import evaluate
from .human_data import chronological_split, load_games, manifest, positions
from .human_policy import MaiaPolicy
from .maia_training import TrainingConfig, fit_temperature, train_personal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=int, required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--time-class", default="blitz")
    parser.add_argument("--max-games", type=int, default=500)
    parser.add_argument("--train-games", type=int, nargs="+", default=[50, 100, 250])
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.max_games < 10 or min(args.train_games) < 1:
        parser.error("invalid game counts")
    torch.set_num_threads(4)
    snapshot = Path(f"runs/maia3/datasets/{args.player}-{args.time_class}-{args.max_games}.json")
    if snapshot.exists():
        games = load_snapshot(snapshot)
    else:
        with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            games = load_games(conn, args.player, args.time_class)[-args.max_games:]
        save_snapshot(snapshot, games)
    train_games, val_games, test_games = chronological_split(games)
    validation, test = positions(val_games), positions(test_games)
    result = {"playerId": args.player, "timeClass": args.time_class, "epochs": args.epochs,
              "validation": manifest(val_games), "test": manifest(test_games), "runs": []}
    for count in args.train_games:
        if count > len(train_games):
            result["runs"].append({"requestedTrainingGames": count, "status": "insufficient_games"})
            continue
        subset = train_games[-count:]
        train = positions(subset)
        familiar = {row.key for row in train}
        policy = MaiaPolicy(args.checkpoint)
        base = evaluate(policy, test, familiar)
        training = train_personal(policy, train, validation, TrainingConfig(epochs=args.epochs))
        temperature = fit_temperature(policy, validation)
        result["runs"].append({"trainingGames": count, "train": manifest(subset), "trainPositions": len(train),
                               "baseTest": base, "personalTest": evaluate(policy, test, familiar, temperature),
                               "temperature": temperature, "training": training})
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        print(count, result["runs"][-1]["personalTest"]["top1"], flush=True)


if __name__ == "__main__":
    main()
