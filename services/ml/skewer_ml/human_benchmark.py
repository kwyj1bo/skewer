"""Measure human move fidelity on identical unseen games, without policy correction."""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import time
from pathlib import Path

import numpy as np
import psycopg
import torch

from .human_data import chronological_split, load_games, manifest, positions
from .human_policy import MaiaPolicy, ResNetPolicy, probabilities


def evaluate(policy, rows, familiar=None, temperature=1.0, batch_size=32) -> dict:
    if not rows:
        raise ValueError("cannot benchmark an empty partition")
    groups = {"all": [], "opening": [], "middlegame": [], "endgame": [],
              "familiar_opening": [], "unfamiliar_opening": [], "repeated": [], "novel": []}
    timings = []
    by_game = {}
    opening_actual, opening_predicted = {}, {}
    for at in range(0, len(rows), batch_size):
        chunk = rows[at:at + batch_size]
        started = time.perf_counter()
        outputs = policy.logits(chunk)
        timings.append((time.perf_counter() - started) * 1000)
        for row, logits in zip(chunk, outputs, strict=True):
            legal = list(row.board.legal_moves)
            target = legal.index(row.played)
            probs = probabilities(logits, temperature)
            rank = np.argsort(-probs)
            result = (int(rank[0] == target), int(target in rank[:3]), int(target in rank[:5]),
                      -float(np.log(max(float(probs[target]), 1e-30))), float(probs[rank[0]]),
                      1.0 / (int(np.flatnonzero(rank == target)[0]) + 1),
                      float(np.square(probs).sum() - 2 * probs[target] + 1))
            groups["all"].append(result)
            by_game.setdefault(row.game_id, []).append(result)
            groups[row.phase].append(result)
            groups["repeated" if row.key in (familiar or set()) else "novel"].append(result)
            if row.phase == "opening":
                key = "familiar_opening" if row.key in (familiar or set()) else "unfamiliar_opening"
                groups[key].append(result)
                actual = f"{row.key}|{row.played.uci()}"
                opening_actual[actual] = opening_actual.get(actual, 0) + 1
                for move, probability in zip(legal, probs, strict=True):
                    predicted = f"{row.key}|{move.uci()}"
                    opening_predicted[predicted] = opening_predicted.get(predicted, 0) + float(probability)
    # Warm up first, then measure single-position requests separately from throughput.
    policy.logits(rows[:1])
    single = []
    for row in rows[:min(32, len(rows))]:
        started = time.perf_counter()
        policy.logits([row])
        single.append((time.perf_counter() - started) * 1000)
    return {**summarize(groups["all"]), "groups": {key: summarize(value) for key, value in groups.items() if key != "all"},
            "games": len({row.game_id for row in rows}),
            "latency": {"singleP50Ms": float(np.median(single)), "singleP95Ms": float(np.percentile(single, 95)),
                        "batchSize": batch_size, "throughputPositionsPerSecond": len(rows) * 1000 / sum(timings)},
            "openingMoveDistributionTV": total_variation(opening_actual, opening_predicted),
            "gameBootstrap95": bootstrap_games(by_game),
            "peakProcessRssBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if platform.system() == "Darwin" else 1024)}


def summarize(values) -> dict:
    if not values:
        return {"positions": 0}
    data = np.array(values)
    ece = 0.0
    for low in np.arange(0, 1, 1 / 15):
        part = data[(data[:, 4] >= low) & (data[:, 4] < low + 1 / 15 + (1e-12 if low > 0.9 else 0))]
        if len(part):
            ece += len(part) / len(data) * abs(part[:, 0].mean() - part[:, 4].mean())
    return {"positions": len(values), "top1": float(data[:, 0].mean()), "top3": float(data[:, 1].mean()),
            "top5": float(data[:, 2].mean()), "nll": float(data[:, 3].mean()), "ece": float(ece),
            "mrr": float(data[:, 5].mean()) if data.shape[1] > 5 else None,
            "brier": float(data[:, 6].mean()) if data.shape[1] > 6 else None}


def total_variation(actual, predicted):
    n = sum(actual.values())
    if not n:
        return None
    return sum(abs(actual.get(key, 0) - predicted.get(key, 0)) for key in actual.keys() | predicted.keys()) / (2 * n)


def bootstrap_games(by_game):
    groups = list(by_game.values())
    rng = np.random.default_rng(7)
    scores = []
    for _ in range(300):
        values = np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        scores.append([values[:, 0].mean(), values[:, 3].mean()])
    intervals = np.percentile(scores, [2.5, 97.5], axis=0)
    return {"top1": intervals[:, 0].tolist(), "nll": intervals[:, 1].tolist(), "replicates": 300, "seed": 7}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--players", type=int, nargs="+", required=True)
    parser.add_argument("--time-class", default="blitz")
    parser.add_argument("--max-games", type=int, default=150)
    parser.add_argument("--models-dir", default="models")
    parser.add_argument("--maia-checkpoint")
    parser.add_argument("--personal-checkpoint", help="Personal Maia checkpoint, for a single player only")
    parser.add_argument("--personal-temperature", type=float, default=1.0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine-positions", type=int, default=0)
    args = parser.parse_args()
    if args.max_games < 10 or args.engine_positions < 0 or (args.personal_checkpoint and len(args.players) != 1):
        parser.error("need at least 10 games, a nonnegative engine sample, and one player for a personal checkpoint")
    torch.set_num_threads(4)
    output = {"hardware": platform.platform(), "torch": torch.__version__, "seed": 7,
              "split": "chronological-70-15-15-deduplicated", "players": []}
    with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        for player_id in args.players:
            games = load_games(conn, player_id, args.time_class)[-args.max_games:]
            train, val, test = chronological_split(games)
            test_rows = positions(test)
            familiar = {row.key for row in positions(train)}
            rating = int(np.median([g.self_elo for g in games]))
            band = "1100" if rating < 1450 else "1500" if rating < 1850 else "1900"
            baseline_path = os.path.join(args.models_dir, f"base-{band}.pt")
            policies = [("resnet_base", ResNetPolicy(baseline_path), baseline_path, 1.0)]
            if args.maia_checkpoint:
                policies.append(("maia3_base", MaiaPolicy(args.maia_checkpoint), args.maia_checkpoint, 1.0))
            if args.personal_checkpoint:
                policies.append(("maia3_personal", MaiaPolicy(args.personal_checkpoint), args.personal_checkpoint,
                                 args.personal_temperature))
            player = {"playerId": player_id, "ratingMedian": rating, "timeClass": args.time_class,
                      "train": manifest(train), "validation": manifest(val), "test": manifest(test), "models": {}}
            for name, policy, path, temperature in policies:
                measured = evaluate(policy, test_rows, familiar, temperature)
                measured["checkpointBytes"] = Path(path).stat().st_size
                if args.engine_positions:
                    from .human_quality import evaluate_quality
                    measured["quality"] = evaluate_quality(policy, test_rows, args.engine_positions, temperature)
                player["models"][name] = measured
                print(player_id, name, measured["top1"], measured["nll"], flush=True)
            output["players"].append(player)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
