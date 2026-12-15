"""Generate research tables and scientific plots from measured JSON artifacts."""

import json
from pathlib import Path


def selected_metrics(report):
    if report.get("hasHistory"):
        return next(r["metrics"] for r in report["historyOptions"] if r["name"] == report["selectedHistory"])
    return report["validation"]


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    root = Path(__file__).resolve().parents[3]
    results = root / "services/ml/results"
    figures = root / "docs/figures"
    figures.mkdir(exist_ok=True)
    study = root / "services/ml/runs/personalization/study-v2"
    protocol = json.loads((study / "protocol.json").read_text())
    names = [c["name"] for c in protocol["cohorts"]]
    labels = [n.replace("1087", "M4rpheus").replace("6545", "EricRosen")
              .replace("14606", "Fins").replace("15173", "Naroditsky") for n in names]
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = np.arange(len(names))
    for i, size in enumerate(("5m", "23m", "79m")):
        values = [json.loads((study / n / f"maia3-{size}/generic/validation.json").read_text())["validation"]["top1"] * 100
                  for n in names]
        ax.bar(x + (i - 1) * .24, values, .24, label=size.upper())
    ax.set(xticks=x, xticklabels=labels, ylabel="Top-1 move match (%)", title="Generic foundation comparison — validation games")
    ax.legend()
    fig.tight_layout()
    fig.savefig(figures / "personalization-foundations.svg")
    plt.close(fig)
    scaling = json.loads((results / "personalization-history-scaling.json").read_text())
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    for cohort in scaling["cohorts"]:
        rows = sorted([r for r in cohort["runs"] if "metrics" in r], key=lambda r: r["games"])
        label = labels[names.index(cohort["name"])]
        axes[0].plot([r["games"] for r in rows], [100 * r["metrics"]["top1"] for r in rows], marker="o", label=label)
        axes[1].plot([r["games"] for r in rows], [r["metrics"]["nll"] for r in rows], marker="o", label=label)
    for axis in axes:
        axis.set(xscale="log", xlabel="Training games (fixed validation holdout)")
    axes[0].set(ylabel="Top-1 move match (%)", title="Historical mixture learning curves")
    axes[1].set(ylabel="Negative log-likelihood", title="Same calibrated 5M neural prior")
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(figures / "personalization-history-scaling.svg")
    plt.close(fig)
    rows = []
    for cohort in protocol["cohorts"]:
        for path in sorted((study / cohort["name"]).glob("maia3-*/*/validation.json")):
            data = json.loads(path.read_text())
            rows.append({"cohort": cohort["name"], "model": path.parent.parent.name,
                         "variant": path.parent.name, "report": data})
    (results / "personalization-validation.json").write_text(json.dumps({"protocol": protocol, "runs": rows}, indent=2) + "\n")
    final_path = results / "personalization-final.json"
    if not final_path.exists():
        return
    final = json.loads(final_path.read_text())
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.5))
    for offset, key in ((-.18, "maia3-5m/generic"), (.18, "selected")):
        values = [r["models"][r["selected"] if key == "selected" else key]["top1"] * 100 for r in final["cohorts"]]
        left.bar(x + offset, values, .36, label="Validation-selected policy" if key == "selected" else "Generic 5M")
    deltas = [r["comparisons"]["overallVs5m"] for r in final["cohorts"]]
    means = np.array([r["top1Delta"] for r in deltas]) * 100
    errors = np.array([[r["top1Delta95"][0], r["top1Delta95"][1]] for r in deltas]).T * 100
    right.errorbar(x, means, yerr=np.maximum(0, np.array([means - errors[0], errors[1] - means])), fmt="o", capsize=4)
    right.axhline(0, color="gray", linewidth=1)
    for axis in (left, right):
        axis.set(xticks=x, xticklabels=labels)
        axis.tick_params(axis="x", rotation=25)
    left.set(ylabel="Top-1 move match (%)", title="Reserved final games")
    left.legend(fontsize=8)
    right.set(ylabel="Gain over generic 5M (percentage points)", title="Paired game bootstrap, 95% intervals")
    fig.tight_layout()
    fig.savefig(figures / "personalization-final.svg")
    plt.close(fig)
    table = ["| Cohort | Games / moves | Generic 5M | Selected | Gain (95% paired interval) | Selected policy |",
             "| --- | ---: | ---: | ---: | --- | --- |"]
    for row in final["cohorts"]:
        base, selected = row["models"]["maia3-5m/generic"], row["models"][row["selected"]]
        delta = row["comparisons"]["overallVs5m"]
        name = labels[names.index(row["name"])]
        choice = next(c["best"] for c in final["frozen"]["cohorts"] if c["name"] == row["name"])
        table.append(f"| {name} | {selected['games']} / {selected['positions']} | {base['top1']:.2%} | "
                     f"{selected['top1']:.2%} | {delta['top1Delta']*100:+.2f} pp "
                     f"[{delta['top1Delta95'][0]*100:+.2f}, {delta['top1Delta95'][1]*100:+.2f}] | "
                     f"{choice['model']} / {choice['variant']} |")
    (root / "docs/personalization-final-table.md").write_text("\n".join(table) + "\n")


if __name__ == "__main__":
    main()
