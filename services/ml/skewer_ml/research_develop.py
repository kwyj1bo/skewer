"""Validation-only model development. This command never opens final game files."""

import argparse
import gc
import json
import time
from dataclasses import asdict
from pathlib import Path

import torch

from .historical_policy import HistoricalMixture, HistoricalPolicy
from .human_benchmark import evaluate
from .human_data import positions
from .human_policy import MaiaPolicy
from .maia_adapters import compact_artifact, merge_adaptation
from .maia_foundation import FOUNDATIONS
from .maia_training import TrainingConfig, fit_temperature, train_personal
from .research_cache import artifact_hashes, cache_identity, checked_cache
from .research_metrics import CachedPolicy, TemperedPolicy
from .research_protocol import verified_games


def report_metrics(policy, rows, familiar):
    result = evaluate(policy, rows, familiar)
    result.pop("latency")
    result["measurement"] = "cached predictions; latency measured separately"
    return result


def measure_candidate(policy, train, validation, games, directory, config=None):
    directory.mkdir(parents=True, exist_ok=True)
    cached = CachedPolicy(policy, validation)
    temperature = fit_temperature(cached, validation)
    neural = TemperedPolicy(cached, temperature)
    familiar = {r.key for r in train}
    result = {"temperature": temperature, "validation": report_metrics(neural, validation, familiar),
              "validationInferenceSeconds": cached.inference_seconds, "historyOptions": [],
              "cacheIdentity": cache_identity(policy.name, games, validation, config)}
    best, chosen = result["validation"]["nll"], None
    # All, recent, recency-weighted, and nearby-rating histories share the same holdout.
    dates = {g.id: g.played_at for g in games}
    recent_ids = {g.id for g in games[-100:]}
    rating = games[-1].self_elo
    variants = [("all", train, None), ("recent100", [r for r in train if r.game_id in recent_ids], None),
                ("recency180", train, 180.0),
                ("rating150", [r for r in train if abs(r.self_elo - rating) <= 150], None)]
    for name, subset, half_life in variants:
        history = HistoricalPolicy.fit(subset, holdout_game_ids={r.game_id for r in validation},
                                       played_at=dates, half_life_days=half_life)
        hybrid = HistoricalMixture(neural, history)
        selection = hybrid.select_alpha(validation)
        metrics = report_metrics(hybrid, validation, familiar)
        result["historyOptions"].append({"name": name, "selection": selection, "metrics": metrics})
        if metrics["nll"] < best - 1e-4:
            best, chosen = metrics["nll"], {"version": 1, "alpha": selection["alpha"], "history": history.to_dict()}
            result["selectedHistory"] = name
    result["selectedNll"] = best
    result["hasHistory"] = chosen is not None
    if not chosen:
        (directory / "history.json").unlink(missing_ok=True)
    if chosen:
        (directory / "history.json").write_text(json.dumps(chosen, sort_keys=True, allow_nan=False) + "\n")
    if config:
        result["config"] = asdict(config)
    result["artifactSha256"] = artifact_hashes(directory)
    (directory / "validation.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result


def develop(folder, models, cohort_names, train_sizes, epochs, strategies, device):
    protocol = json.loads((folder / "protocol.json").read_text())
    if (folder / "frozen.json").exists():
        raise ValueError("study frozen; start a new development study")
    for cohort in protocol["cohorts"]:
        if cohort_names and cohort["name"] not in cohort_names:
            continue
        games = verified_games(folder, cohort, "train")
        validation = positions(verified_games(folder, cohort, "validation"))
        # A cap bounds each foundation comparison while every history uses only training games.
        full_train = positions(games)
        for model in models:
            checkpoint = Path(f"runs/maia3/{model}.pt")
            FOUNDATIONS[model].verify(checkpoint)
            generic_dir = folder / cohort["name"] / model / "generic"
            if checked_cache(generic_dir, cache_identity(model, games, validation)) is None:
                policy = MaiaPolicy(str(checkpoint), device=device, model=model)
                result = measure_candidate(policy, full_train, validation, games, generic_dir)
                print(cohort["name"], model, "generic", result["selectedNll"], flush=True)
                del policy
                gc.collect()
            for count in train_sizes:
                if count > len(games):
                    continue
                subset = games[-count:]
                train = positions(subset)
                for strategy in strategies:
                    directory = folder / cohort["name"] / model / f"{strategy}-{count}"
                    config = TrainingConfig(strategy=strategy, epochs=epochs, patience=2,
                                            learning_rate=1e-3 if strategy == "player128" else 1e-4)
                    if checked_cache(directory, cache_identity(model, subset, validation, config)) is not None:
                        continue
                    directory.mkdir(parents=True, exist_ok=True)
                    policy = MaiaPolicy(str(checkpoint), device=device, model=model)
                    started = time.perf_counter()
                    training = train_personal(policy, train, validation, config,
                                              resume_path=directory / "resume.pt")
                    if strategy in {"lora4", "lora8", "player128"}:
                        torch.save(compact_artifact(policy.model), directory / "adapter.pt")
                        merge_adaptation(policy.model)
                    torch.save({"model_state_dict": policy.model.cpu().state_dict()}, directory / "personal.pt")
                    policy.cfg.device = "cpu"
                    result = measure_candidate(policy, train, validation, subset, directory, config)
                    result.update({"training": training, "totalSeconds": time.perf_counter() - started})
                    (directory / "validation.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
                    print(cohort["name"], model, strategy, count, result["selectedNll"], flush=True)
                    del policy
                    gc.collect()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=Path("runs/personalization/study-v2"))
    parser.add_argument("--models", nargs="+", choices=FOUNDATIONS, default=list(FOUNDATIONS))
    parser.add_argument("--cohorts", nargs="*")
    parser.add_argument("--train-sizes", nargs="*", type=int, default=[])
    parser.add_argument("--strategies", nargs="+", default=["last2"])
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--device", choices=["cpu", "mps"], default="cpu")
    args = parser.parse_args()
    torch.set_num_threads(4)
    develop(args.study, args.models, args.cohorts, args.train_sizes, args.epochs, args.strategies, args.device)


if __name__ == "__main__":
    main()
