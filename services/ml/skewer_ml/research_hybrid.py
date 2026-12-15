"""Combine already-trained neural candidates with the full permitted training history."""

import json
import shutil
from pathlib import Path

import torch

from .historical_policy import HistoricalMixture, HistoricalPolicy
from .human_data import manifest, positions
from .human_policy import MaiaPolicy
from .research_cache import artifact_hashes
from .research_develop import report_metrics
from .research_metrics import CachedPolicy, TemperedPolicy
from .research_protocol import verified_games


def main():
    torch.set_num_threads(4)
    study = Path("runs/personalization/study-v2")
    if (study / "frozen.json").exists():
        raise ValueError("cannot add candidates after freezing")
    protocol = json.loads((study / "protocol.json").read_text())
    for cohort in protocol["cohorts"]:
        games = verified_games(study, cohort, "train")
        rows = positions(games)
        validation = positions(verified_games(study, cohort, "validation"))
        history = HistoricalPolicy.fit(rows, holdout_game_ids={r.game_id for r in validation})
        familiar = set(history.counts)
        for path in sorted((study / cohort["name"]).glob("maia3-*/*/validation.json")):
            directory = path.parent
            if "full-history" in directory.name or not (directory / "personal.pt").exists():
                continue
            destination = directory.with_name(directory.name + "-full-history")
            if destination.exists():
                raise ValueError("hybrid results already exist")
            measured = json.loads(path.read_text())
            neural = MaiaPolicy(str(directory / "personal.pt"), model=directory.parent.name)
            cached = CachedPolicy(neural, validation)
            mixture = HistoricalMixture(TemperedPolicy(cached, measured["temperature"]), history)
            selection = mixture.select_alpha(validation)
            metrics = report_metrics(mixture, validation, familiar)
            destination.mkdir()
            shutil.copyfile(directory / "personal.pt", destination / "personal.pt")
            measured["historyTrainingManifest"] = manifest(games)
            measured["parentCandidate"] = str(directory.relative_to(study))
            measured["hasHistory"] = not selection["genericFallback"]
            measured["selectedHistory"] = "full-training-history"
            measured["historyOptions"] = [{"name": measured["selectedHistory"], "selection": selection, "metrics": metrics}]
            measured["selectedNll"] = metrics["nll"]
            if measured["hasHistory"]:
                (destination / "history.json").write_text(json.dumps(
                    {"version": 1, "alpha": selection["alpha"], "history": history.to_dict()}, allow_nan=False) + "\n")
            measured["artifactSha256"] = artifact_hashes(destination)
            (destination / "validation.json").write_text(json.dumps(measured, indent=2, allow_nan=False) + "\n")
            print(cohort["name"], destination.name, metrics["top1"], metrics["nll"], flush=True)


if __name__ == "__main__":
    main()
