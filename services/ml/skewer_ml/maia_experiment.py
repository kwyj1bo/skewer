"""Bounded, reproducible Maia personalization experiments on stored public games."""

import argparse
import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path

import psycopg
import torch

from .historical_policy import HistoricalMixture, HistoricalPolicy
from .human_benchmark import evaluate
from .human_data import chronological_split, load_games, manifest, positions
from .human_policy import MaiaPolicy
from .maia_adapters import compact_artifact, merge_adaptation
from .maia_export import MaiaOnnxPolicy, export_policy
from .maia_training import TrainingConfig, fit_temperature, train_personal
from .research_metrics import CachedPolicy, TemperedPolicy


def personalize(policy, games, out: Path, config: TrainingConfig, progress=lambda value: None):
    train_games, val_games, test_games = chronological_split(games)
    train, validation, test = positions(train_games), positions(val_games), positions(test_games)
    if min(len(train), len(validation), len(test)) < 50:
        raise ValueError("each partition needs at least 50 eligible human moves")
    familiar = {row.key for row in train}
    base = MaiaPolicy(policy.cfg.checkpoint_path, device=policy.cfg.device, model=policy.name)
    base_cache = CachedPolicy(base, validation)
    base_temperature = fit_temperature(base_cache, validation)
    base_calibrated = evaluate(base_cache, validation, temperature=base_temperature)
    metrics = train_personal(policy, train, validation, config, progress)
    temperature = accept_calibrated_neural(policy, base, validation, metrics, base_calibrated, base_temperature)
    history = HistoricalPolicy.fit(train, holdout_game_ids={r.game_id for r in validation + test})
    mixture = HistoricalMixture(TemperedPolicy(policy, temperature), history)
    history_selection = mixture.select_alpha(validation)
    out.mkdir(parents=True, exist_ok=True)
    if history_selection["genericFallback"]:
        (out / "history.json").unlink(missing_ok=True)
    if not history_selection["genericFallback"]:
        (out / "history.json").write_text(json.dumps({"version": 1, "alpha": history_selection["alpha"],
                                                      "history": history.to_dict()}, allow_nan=False) + "\n")
    if metrics["personal"] and config.strategy in {"lora4", "lora8", "player128"}:
        torch.save(compact_artifact(policy.model), out / "adapter.pt")
        merge_adaptation(policy.model)
    torch.save({"model_state_dict": policy.model.cpu().state_dict()}, out / "personal.pt")
    policy.cfg.device = "cpu"
    progress({"stage": "export", "completed": 0, "total": 1})
    export = export_policy(policy, str(out / "personal.onnx"), validation[:128])
    base.model.cpu().eval()
    base.cfg.device = "cpu"
    result = {**metrics, "modelFamily": "maia3", "base_model": policy.name, "temperature": temperature, "baseTemperature": base_temperature,
              "checkpointSha256": hashlib.sha256(Path(policy.cfg.checkpoint_path).read_bytes()).hexdigest(),
              "games": len(games), "train_positions": len(train), "val_positions": len(validation),
              "test_positions": len(test), "loaded_positions": len(train) + len(validation) + len(test),
              "train_games": len(train_games), "val_games": len(val_games), "test_games": len(test_games),
              "split": "chronological-70-15-15-deduplicated", "config": asdict(config),
              "partitions": {"train": manifest(train_games), "validation": manifest(val_games), "test": manifest(test_games)},
              "conditioning": {"selfElo": round(sum(g.self_elo for g in train_games) / len(train_games)),
                               "opponentElo": round(sum(g.opponent_elo for g in train_games) / len(train_games)),
                               "timeInfo": False, "history": policy.cfg.history},
              "neuralPersonal": metrics["personal"],
              "personal": metrics["personal"] or not history_selection["genericFallback"],
              "historical": history_selection, "selectedValidation": evaluate(mixture, validation, familiar),
              "test": {"base": evaluate(base, test, familiar),
                       "calibratedBase": evaluate(base, test, familiar, base_temperature),
                       "neural": evaluate(policy, test, familiar, temperature),
                       "selected": evaluate(mixture, test, familiar),
                       "deployed": evaluate(HistoricalMixture(TemperedPolicy(
                           MaiaOnnxPolicy(out / "personal.onnx", policy), temperature), history, mixture.alpha),
                           test, familiar)},
              "export": export}
    (out / "metrics.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result


def accept_calibrated_neural(policy, base, validation, metrics, base_calibrated, base_temperature):
    selected_cache = CachedPolicy(policy, validation)
    temperature = fit_temperature(selected_cache, validation)
    selected_calibrated = evaluate(selected_cache, validation, temperature=temperature)
    metrics["neuralAcceptance"] = {"baseCalibratedNll": base_calibrated["nll"],
                                   "candidateCalibratedNll": selected_calibrated["nll"],
                                   "minimumNllGain": 1e-4}
    if not metrics["personal"] or selected_calibrated["nll"] >= base_calibrated["nll"] - 1e-4:
        policy.model = base.model
        metrics["personal"] = False
        metrics["tuned"] = metrics["base"]
        return base_temperature
    return temperature


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=int, required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--model", choices=["maia3-5m", "maia3-23m", "maia3-79m"], default="maia3-5m")
    parser.add_argument("--time-class", default="blitz")
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--strategy", choices=["head", "last1", "last2", "last4", "full", "lora4", "lora8", "player128"], default="last2")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.games < 10:
        parser.error("at least 10 games are required")
    torch.set_num_threads(4)
    with psycopg.connect(os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        games = load_games(conn, args.player, args.time_class)[-args.games:]
    metrics = personalize(MaiaPolicy(args.checkpoint, model=args.model), games, args.out,
                          TrainingConfig(strategy=args.strategy, epochs=args.epochs))
    print(json.dumps({"personal": metrics["personal"], "baseNll": metrics["base"]["nll"],
                      "tunedNll": metrics["tuned"]["nll"], "testNll": metrics["test"]["deployed"]["nll"]}))


if __name__ == "__main__":
    main()
