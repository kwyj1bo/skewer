"""Bounded context residual development and time-control ablation, without final labels."""

import argparse
import gc
import json
from pathlib import Path

import torch

from .context_policy import fit_context
from .human_data import manifest, positions
from .human_policy import MaiaPolicy
from .maia_training import fit_temperature
from .research_cache import artifact_hashes, cache_identity
from .research_develop import report_metrics
from .research_metrics import CachedPolicy, TemperedPolicy
from .research_protocol import verified_games


def develop_context(folder, train_games=100, epochs=10):
    if (folder / "frozen.json").exists():
        raise ValueError("study frozen; cannot develop more context candidates")
    protocol = json.loads((folder / "protocol.json").read_text())
    results = []
    for cohort in protocol["cohorts"]:
        games = verified_games(folder, cohort, "train")[-train_games:]
        validation_games = verified_games(folder, cohort, "validation")
        train, validation = positions(games), positions(validation_games)
        neural = MaiaPolicy("runs/maia3/maia3-5m.pt")
        # These caches never include final positions.
        train_neural, val_neural = CachedPolicy(neural, train), CachedPolicy(neural, validation)
        cached = CombinedCache(train_neural, val_neural)
        familiar = {r.key for r in train}
        for use_time_control in (True, False):
            name = "context" if use_time_control else "context-no-time"
            directory = folder / cohort["name"] / "maia3-5m" / f"{name}-{train_games}"
            directory.mkdir(parents=True, exist_ok=True)
            policy, training = fit_context(cached, train, validation, epochs=epochs,
                                           use_time_control=use_time_control)
            temperature = fit_temperature(policy, validation)
            metrics = report_metrics(TemperedPolicy(policy, temperature), validation, familiar)
            policy.save(directory / "context.json")
            result = {"temperature": temperature, "validation": metrics, "selectedNll": metrics["nll"],
                      "hasHistory": False, "historyOptions": [], "training": training,
                      "config": {"strategy": name, "epochs": epochs, "trainGames": train_games,
                                 "includeClock": False, "useTimeControl": use_time_control},
                      "partitions": {"train": manifest(games), "validation": manifest(validation_games)},
                      "validationInferenceSeconds": val_neural.inference_seconds}
            result["cacheIdentity"] = cache_identity("maia3-5m", games, validation, result["config"])
            result["artifactSha256"] = artifact_hashes(directory)
            (directory / "validation.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
            results.append({"cohort": cohort["name"], "candidate": name, "validationNll": metrics["nll"],
                            "top1": metrics["top1"], "personal": training["personal"]})
            print(results[-1], flush=True)
        del neural, train_neural, val_neural, cached
        gc.collect()
    return results


class CombinedCache:
    def __init__(self, *caches):
        self.name = "maia3-5m-frozen-cached"
        self.values = {key: value for cache in caches for key, value in cache.values.items()}

    def logits(self, rows):
        return [self.values[(row.game_id, row.ply)] for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=Path("runs/personalization/study-v2"))
    parser.add_argument("--train-games", type=int, default=100)
    parser.add_argument("--epochs", type=int, default=10)
    args = parser.parse_args()
    if min(args.train_games, args.epochs) < 1:
        parser.error("training games and epochs must be positive")
    torch.set_num_threads(4)
    develop_context(args.study, args.train_games, args.epochs)


if __name__ == "__main__":
    main()
