"""Freeze validation choices, then consume reserved final games once."""

import argparse
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path

import torch

from .context_policy import ContextPolicy
from .historical_policy import HistoricalMixture, HistoricalPolicy
from .human_data import manifest, positions
from .human_policy import MaiaPolicy, ResNetPolicy
from .human_quality import evaluate_quality
from .maia_foundation import FOUNDATIONS
from .maia_training import TrainingConfig
from .research_cache import cache_identity, checked_cache
from .research_develop import report_metrics
from .research_metrics import CachedPolicy, TemperedPolicy, paired_bootstrap
from .research_protocol import validate_partitions, verified_games
from .resnet_comparison import personalize_resnet
from .train import save


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_digest():
    root = Path(__file__).parent
    content = "\n".join(f"{p.name}:{digest(p)}" for p in sorted(root.glob("*.py")))
    return hashlib.sha256(content.encode()).hexdigest()


def freeze(folder):
    if (folder / "frozen.json").exists():
        raise ValueError("study is already frozen")
    for model, foundation in FOUNDATIONS.items():
        foundation.verify(Path(f"runs/maia3/{model}.pt"))
    protocol = json.loads((folder / "protocol.json").read_text())
    integrity = validate_partitions({c["name"]: {part: verified_games(folder, c, part)
                                                for part in ("train", "validation", "final")}
                                      for c in protocol["cohorts"]})
    result = {"globalIntegrity": integrity, "protocolSha256": digest(folder / "protocol.json"), "seed": 7, "sourceSha256": source_digest(), "cohorts": []}
    for cohort in protocol["cohorts"]:
        candidates = []
        root = folder / cohort["name"]
        games = verified_games(folder, cohort, "train")
        validation_games = verified_games(folder, cohort, "validation")
        validation = positions(validation_games)
        for path in sorted(root.glob("maia3-*/*/validation.json")):
            measured = json.loads(path.read_text())
            validate_candidate(path, measured, games, validation)
            candidates.append({"model": path.parent.parent.name, "variant": path.parent.name,
                               "validationNll": measured["selectedNll"],
                               "foundationSha256": FOUNDATIONS[path.parent.parent.name].sha256,
                               "files": {str(p.relative_to(folder)): digest(p) for p in path.parent.iterdir()
                                         if p.name in {"validation.json", "personal.pt", "history.json", "context.json"}}})
        if not candidates:
            raise ValueError("every cohort needs validated candidates")
        if any(not any(c["model"] == model and c["variant"] == "generic" for c in candidates)
               for model in FOUNDATIONS):
            raise ValueError("every foundation needs a validated generic baseline")
        best = min(candidates, key=lambda c: c["validationNll"])
        best_by_model = {m: min([c for c in candidates if c["model"] == m], key=lambda c: c["validationNll"])
                         for m in FOUNDATIONS if any(c["model"] == m for c in candidates)}
        experimental = {}
        for kind, prefixes in (("compact", ("player128", "lora")), ("context", ("context",))):
            group = [c for c in candidates if c["variant"].startswith(prefixes)]
            if group:
                experimental[kind] = min(group, key=lambda c: c["validationNll"])
        result["cohorts"].append({"name": cohort["name"], "best": best, "bestByModel": best_by_model,
                                  "bestExperimental": experimental,
                                  "candidates": candidates,
                                  "resnet": freeze_resnet(folder, cohort, games, validation)})
    result["foundations"] = {m: FOUNDATIONS[m].sha256 for m in FOUNDATIONS}
    with (folder / "frozen.json").open("x") as target:
        target.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result


def validate_candidate(path, measured, games, validation):
    """Bind selection metrics to the current data, configuration, and inference files."""
    variant, model = path.parent.name, path.parent.parent.name
    config = measured.get("config")
    if variant == "generic":
        training, config = games, None
    elif variant.startswith("context"):
        if not isinstance(config, dict) or config.get("trainGames", 0) <= 0:
            raise ValueError(f"context candidate lacks training configuration: {path}")
        training = games[-config["trainGames"]:]
    else:
        if not isinstance(config, dict):
            raise ValueError(f"candidate lacks training configuration: {path}")
        config = TrainingConfig(**config)
        variant_base = variant.removesuffix("-full-history")
        strategy, count = variant_base.rsplit("-", 1)
        if config.strategy != strategy or not 0 < int(count) <= len(games):
            raise ValueError(f"candidate configuration differs from variant: {path}")
        training = games[-int(count):]
    checked_cache(path.parent, cache_identity(model, training, validation, config))
    if variant.endswith("-full-history") and measured.get("historyTrainingManifest") != manifest(games):
        raise ValueError(f"candidate history training data changed: {path}")
    expected = {name: digest(path.parent / name) for name in ("personal.pt", "context.json", "history.json")
                if (path.parent / name).exists()}
    if measured.get("artifactSha256") != expected:
        raise ValueError(f"candidate inference artifacts differ from validation: {path}")
    inference_files = set(expected) - {"history.json"}
    required = set() if variant == "generic" else {"context.json"} if variant.startswith("context") else {"personal.pt"}
    if inference_files != required:
        raise ValueError(f"candidate inference files differ from variant: {path}")
    if bool(measured.get("hasHistory")) != ("history.json" in expected):
        raise ValueError(f"candidate history metadata differs from artifacts: {path}")
    if not math.isfinite(measured["selectedNll"]) or measured["selectedNll"] < 0:
        raise ValueError(f"candidate validation NLL is invalid: {path}")
    if not math.isfinite(measured["temperature"]) or measured["temperature"] <= 0:
        raise ValueError(f"candidate temperature is invalid: {path}")
    metrics = measured["validation"]
    if measured.get("hasHistory"):
        matches = [option["metrics"] for option in measured["historyOptions"]
                   if option["name"] == measured["selectedHistory"]]
        if len(matches) != 1:
            raise ValueError(f"candidate history selection is ambiguous: {path}")
        metrics = matches[0]
    if not math.isclose(measured["selectedNll"], metrics["nll"], rel_tol=1e-10, abs_tol=1e-10):
        raise ValueError(f"candidate selected NLL differs from measured policy: {path}")


def freeze_resnet(folder, cohort, games, validation):
    """Fit the reference before sealing choices, without reading final positions."""
    directory = folder / cohort["name"] / "resnet"
    directory.mkdir(exist_ok=True)
    rating = sum(g.self_elo for g in games) / len(games)
    band = "1100" if rating < 1450 else "1500" if rating < 1850 else "1900"
    base = Path(f"models/base-{band}.pt")
    train = positions(games[-100:])
    measured, policy = personalize_resnet(str(base), train, validation, validation, {r.key for r in train})
    measured.pop("test")
    save(policy.model, str(directory / "personal.pt"), {})
    (directory / "validation.json").write_text(json.dumps(measured, indent=2, allow_nan=False) + "\n")
    return {"base": str(base), "baseSha256": digest(base),
            "files": {str(p.relative_to(folder)): digest(p) for p in directory.iterdir()
                      if p.name in {"personal.pt", "validation.json"}}}


def load_candidate(folder, cohort_name, spec, *, history=True):
    for name, expected in spec["files"].items():
        if digest(folder / name) != expected:
            raise ValueError("frozen candidate changed")
    directory = folder / cohort_name / spec["model"] / spec["variant"]
    foundation = Path(f"runs/maia3/{spec['model']}.pt")
    FOUNDATIONS[spec["model"]].verify(foundation)
    if spec.get("foundationSha256") != digest(foundation):
        raise ValueError("frozen foundation changed")
    for filename in ("personal.pt", "context.json", "history.json"):
        path = directory / filename
        if path.exists() and str(path.relative_to(folder)) not in spec["files"]:
            raise ValueError("unfrozen candidate artifact appeared")
    personal = directory / "personal.pt"
    checkpoint = personal if personal.exists() else foundation
    neural = MaiaPolicy(str(checkpoint), model=spec["model"])
    if (directory / "context.json").exists():
        neural = ContextPolicy.load(neural, directory / "context.json")
    metadata = json.loads((directory / "validation.json").read_text())
    policy = TemperedPolicy(neural, metadata["temperature"])
    if history and metadata.get("hasHistory"):
        artifact = json.loads((directory / "history.json").read_text())
        policy = HistoricalMixture(policy, HistoricalPolicy.from_dict(artifact["history"]),
                                   artifact["alpha"] if artifact["alpha"] is not None else math.inf)
    return policy


def candidate_predictions(folder, cohort_name, spec, rows, neural_caches, *, history=True):
    """Share native inference across neural and historical policy comparisons."""
    key = (spec["model"], spec["variant"])
    if key not in neural_caches:
        neural_caches[key] = CachedPolicy(load_candidate(folder, cohort_name, spec, history=False), rows)
    neural = neural_caches[key]
    directory = folder / cohort_name / spec["model"] / spec["variant"]
    metadata = json.loads((directory / "validation.json").read_text())
    if not history or not metadata.get("hasHistory"):
        return neural
    artifact = json.loads((directory / "history.json").read_text())
    mixture = HistoricalMixture(neural, HistoricalPolicy.from_dict(artifact["history"]),
                                artifact["alpha"] if artifact["alpha"] is not None else math.inf)
    cached = CachedPolicy(mixture, rows)
    cached.inference_seconds = neural.inference_seconds
    return cached


def final_evaluation(folder, out):
    frozen = json.loads((folder / "frozen.json").read_text())
    if source_digest() != frozen["sourceSha256"]:
        raise ValueError("policy source changed after architecture freeze")
    if digest(folder / "protocol.json") != frozen["protocolSha256"]:
        raise ValueError("reserved protocol changed after freeze")
    # Create the receipt before reading labels. A failed run needs an explicit audit, not silent reruns.
    with (folder / "final-consumed.json").open("x") as receipt:
        receipt.write(json.dumps({"frozenSha256": digest(folder / "frozen.json"),
                                  "startedUtc": datetime.now(UTC).isoformat()}) + "\n")
    protocol = json.loads((folder / "protocol.json").read_text())
    report = {"protocol": protocol, "frozen": frozen, "cohorts": [],
              "limitations": ["Returning-player holdouts are fresh retrospective games, not future development data.",
                              "Cohorts are mostly high-rated and do not represent all chess players.",
                              "Maia cutoff is documented, not an independent reconstruction of pretraining membership.",
                              "Cached metrics omit latency; see separate foundation engineering measurements.",
                              "Move-quality checks sample one move at up to 32 positions and are exploratory."]}
    for cohort, choice in zip(protocol["cohorts"], frozen["cohorts"], strict=True):
        if cohort["name"] != choice["name"]:
            raise ValueError("frozen cohort order changed")
        games = verified_games(folder, cohort, "train")
        final = positions(verified_games(folder, cohort, "final"))
        familiar = {r.key for r in positions(games)}
        record = {"name": cohort["name"], "models": {}, "comparisons": {},
                  "trainRatingMean": sum(g.self_elo for g in games) / len(games)}
        caches, neural_caches = {}, {}
        for model in FOUNDATIONS:
            generic = next(c for c in choice["candidates"] if c["model"] == model and c["variant"] == "generic")
            for label, spec, with_history in ((model + "/generic", generic, False),
                                              (model + "/history", generic, True),
                                              (model + "/selected", choice["bestByModel"][model], True),
                                              (model + "/selected-neural", choice["bestByModel"][model], False)):
                cache = candidate_predictions(folder, cohort["name"], spec, final, neural_caches, history=with_history)
                record["models"][label] = report_metrics(cache, final, familiar)
                record["models"][label]["nativeInferenceSeconds"] = cache.inference_seconds
                caches[label] = cache
            record["comparisons"][model] = paired_bootstrap(caches[model + "/generic"], caches[model + "/selected"], final)
        for kind, spec in choice["bestExperimental"].items():
            label = "experimental/" + kind
            cache = candidate_predictions(folder, cohort["name"], spec, final, neural_caches)
            record["models"][label] = report_metrics(cache, final, familiar)
            record["comparisons"][label] = paired_bootstrap(caches["maia3-5m/generic"], cache, final)
        # The old ResNet may overlap these games through its documented November 2026 corpus.
        resnet = choice["resnet"]
        if digest(Path(resnet["base"])) != resnet["baseSha256"]:
            raise ValueError("frozen ResNet foundation changed")
        for name, expected in resnet["files"].items():
            if digest(folder / name) != expected:
                raise ValueError("frozen ResNet reference changed")
        directory = folder / cohort["name"] / "resnet"
        metadata = json.loads((directory / "validation.json").read_text())
        record["models"]["resnet/generic"] = report_metrics(
            CachedPolicy(ResNetPolicy(resnet["base"]), final), final, familiar)
        personal = TemperedPolicy(ResNetPolicy(str(directory / "personal.pt")), metadata["temperature"])
        record["models"]["resnet/personal"] = {**metadata, "test": report_metrics(
            CachedPolicy(personal, final), final, familiar)}
        record["resnetPretrainingOverlapPossible"] = any(g.played_at < datetime(2026, 12, 1, tzinfo=UTC)
                                                        for g in verified_games(folder, cohort, "final"))
        selected_label = choice["best"]["model"] + "/selected"
        record["selected"] = selected_label
        record["quality"] = {"generic5m": evaluate_quality(caches["maia3-5m/generic"], final, 32),
                             "selected": evaluate_quality(caches[selected_label], final, 32)}
        record["comparisons"]["overallVs5m"] = paired_bootstrap(caches["maia3-5m/generic"], caches[selected_label], final)
        report["cohorts"].append(record)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        print(cohort["name"], selected_label, record["models"][selected_label]["top1"], flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "evaluate"])
    parser.add_argument("--study", type=Path, default=Path("runs/personalization/study-v2"))
    parser.add_argument("--out", type=Path, default=Path("results/personalization-final.json"))
    args = parser.parse_args()
    torch.set_num_threads(4)
    freeze(args.study) if args.action == "freeze" else final_evaluation(args.study, args.out)


if __name__ == "__main__":
    main()
