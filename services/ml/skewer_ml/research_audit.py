"""Recompute legacy validation evidence from saved candidates before freezing."""

import gc
import json
from pathlib import Path

import torch

from .context_policy import ContextPolicy
from .human_data import manifest, positions
from .human_policy import MaiaPolicy
from .maia_foundation import FOUNDATIONS
from .maia_training import TrainingConfig, fit_temperature
from .research_cache import artifact_hashes, cache_identity
from .research_develop import measure_candidate, report_metrics
from .research_metrics import CachedPolicy, TemperedPolicy
from .research_protocol import verified_games


def audit(folder):
    if (folder / "frozen.json").exists() or (folder / "final-consumed.json").exists():
        raise ValueError("cannot revise validation evidence after freeze")
    protocol = json.loads((folder / "protocol.json").read_text())
    for cohort in protocol["cohorts"]:
        games = verified_games(folder, cohort, "train")
        validation = positions(verified_games(folder, cohort, "validation"))
        for path in sorted((folder / cohort["name"]).glob("maia3-*/*/validation.json")):
            old = json.loads(path.read_text())
            directory = path.parent
            model, variant = directory.parent.name, directory.name
            if variant.endswith("-full-history"):
                raise ValueError("audit parent candidates before creating full-history mixtures")
            FOUNDATIONS[model].verify(Path(f"runs/maia3/{model}.pt"))
            count = len(games) if variant == "generic" else int(variant.rsplit("-", 1)[1])
            subset = games[-count:]
            train = positions(subset)
            config = old.get("config")
            expected = cache_identity(model, subset, validation, config)
            legacy_expected = {k: v for k, v in expected.items() if k != "contextSha256"}
            if old.get("cacheIdentity") is not None and old["cacheIdentity"] not in (expected, legacy_expected):
                raise ValueError(f"conflicting legacy provenance: {directory}")
            hashes = artifact_hashes(directory)
            if old.get("artifactSha256") == hashes and old.get("cacheIdentity") == expected:
                continue
            checkpoint = directory / "personal.pt"
            neural = MaiaPolicy(str(checkpoint if checkpoint.exists() else Path(f"runs/maia3/{model}.pt")), model=model)
            if variant.startswith("context"):
                if old["partitions"] != {"train": manifest(subset),
                                         "validation": manifest(verified_games(folder, cohort, "validation"))}:
                    raise ValueError("context dataset provenance changed")
                policy = ContextPolicy.load(neural, directory / "context.json")
                cached = CachedPolicy(policy, validation)
                temperature = fit_temperature(cached, validation)
                metrics = report_metrics(TemperedPolicy(cached, temperature), validation, {r.key for r in train})
                result = {**old, "temperature": temperature, "validation": metrics,
                          "selectedNll": metrics["nll"], "cacheIdentity": expected,
                          "artifactSha256": hashes, "validationInferenceSeconds": cached.inference_seconds}
            else:
                result = measure_candidate(neural, train, validation, subset, directory,
                                           TrainingConfig(**config) if config else None)
                for key in ("training", "totalSeconds"):
                    if key in old:
                        result[key] = old[key]
            result["provenanceAudit"] = {"method": "recomputed from saved checkpoint and verified train/validation snapshots",
                                          "previousSelectedNll": old["selectedNll"],
                                          "nllDifference": result["selectedNll"] - old["selectedNll"]}
            path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
            print(cohort["name"], model, variant, result["selectedNll"], flush=True)
            del neural
            gc.collect()


def main():
    torch.set_num_threads(4)
    audit(Path("runs/personalization/study-v2"))


if __name__ == "__main__":
    main()
