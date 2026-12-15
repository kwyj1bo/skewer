"""Fixed-holdout training-history learning curves using only validation games."""

import json
from pathlib import Path

import torch

from .historical_policy import HistoricalMixture, HistoricalPolicy
from .human_data import positions
from .human_policy import MaiaPolicy
from .maia_training import fit_temperature
from .research_develop import report_metrics
from .research_metrics import CachedPolicy, TemperedPolicy
from .research_protocol import verified_games


def main():
    torch.set_num_threads(2)
    folder = Path("runs/personalization/study-v2")
    protocol = json.loads((folder / "protocol.json").read_text())
    output = {"evaluation": "validation only; fixed holdouts, same calibrated generic 5M prior", "cohorts": []}
    for cohort in protocol["cohorts"]:
        games = verified_games(folder, cohort, "train")
        rows = positions(games)
        validation = positions(verified_games(folder, cohort, "validation"))
        cached = CachedPolicy(MaiaPolicy("runs/maia3/maia3-5m.pt"), validation)
        temperature = fit_temperature(cached, validation)
        neural = TemperedPolicy(cached, temperature)
        record = {"name": cohort["name"], "availableTrainingGames": len(games), "runs": []}
        for count in dict.fromkeys([20, 50, 100, 250, 500, 1000, 2000, 5000, len(games)]):
            if count > len(games):
                record["runs"].append({"games": count, "status": "insufficient_history"})
                continue
            ids = {g.id for g in games[-count:]}
            subset = [r for r in rows if r.game_id in ids]
            history = HistoricalPolicy.fit(subset, holdout_game_ids={r.game_id for r in validation})
            mixture = HistoricalMixture(neural, history)
            selection = mixture.select_alpha(validation)
            measured = report_metrics(mixture, validation, {r.key for r in subset})
            record["runs"].append({"games": count, "positions": len(subset), "selection": selection, "metrics": measured,
                                   "historyBytes": len(json.dumps(history.to_dict()).encode())})
            print(cohort["name"], count, measured["top1"], measured["nll"], flush=True)
        output["cohorts"].append(record)
        Path("results/personalization-history-scaling.json").write_text(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()
