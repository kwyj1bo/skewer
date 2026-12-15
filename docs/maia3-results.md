# Maia-3 evaluation results

These measurements come from local public-game snapshots and the committed JSON reports. They are small experiments, not population-wide performance estimates.

The main comparison uses 100 distinct blitz games per player. The oldest 70 train the personal model. The next 15 select weights and temperature. The newest 15 measure test performance. Every model sees the same test games for that player.

## Four-model comparison

Raw report: [`maia3-four-models-100.json`](../services/ml/results/maia3-four-models-100.json).

| Player | Test moves / games | ResNet base | ResNet selected after tuning | Maia-3 base | Maia-3 selected, ONNX |
|---|---:|---:|---:|---:|---:|
| M4rpheus | 580 / 15 | 45.86% | 44.48% | 59.31% | 60.86% |
| EricRosen | 632 / 15 | 33.54% | 33.54% | 54.43% | 54.43% |
| DrNykterstein, diagnostic only | 563 / 15 | 39.08% | 39.08% | 58.44% | 60.39% |

Values are top-1 legal-move prediction accuracy. Selection uses validation likelihood, not test accuracy. A validation improvement can therefore reduce test move matching, as the ResNet result for M4rpheus shows.

Maia adaptation passed validation for M4rpheus and DrNykterstein. It did not improve EricRosen's validation likelihood. That run keeps generic weights and calibrates their temperature. It is not labelled a personal model.

M4rpheus's Maia test NLL decreased from 1.214 to 1.175. EricRosen's selected generic probabilities changed NLL from 1.351 to 1.344 through temperature alone. DrNykterstein's diagnostic NLL decreased from 1.265 to 1.249.

The raw report includes top-3/top-5 accuracy, NLL, 15-bin calibration error, game-level bootstrap intervals, phase breakdowns, familiar/unfamiliar openings, latency, process memory, and sampled move quality. Opening distribution distance compares joint position/move frequencies with the full predicted distribution. It does not force opening moves during play.

### Pretraining overlap audit

M4rpheus's test games are from December 10–13, 2026. EricRosen's are from December 9, 2026. These dates follow Maia-3's declared July 2025 training endpoint and Skewer's documented November 2026 ResNet training period.

DrNykterstein's stored test games span July 2023–November 2026. Five precede Maia-3's declared endpoint, and all precede the ResNet endpoint. Their membership in pretraining cannot be ruled out. Do not use that row as evidence of generalization beyond pretraining.

The original ResNet corpus membership was not independently reconstructed. The two later test sets avoid its documented training dates. This is stronger evidence than a game-level fine-tuning split alone, but it still depends on the checkpoint's recorded provenance.

## Personalization strategy

M4rpheus, the same 100 games and identical test partition:

| Strategy | Maximum epochs | Test top-1 |
|---|---:|---:|
| Generic Maia-3 | — | 59.31% |
| Policy projections only | 3 | 58.62% |
| Final two blocks and policy projections | 3 | 60.86% |
| Full network | 2 | 60.69% |

Head-only adaptation improved validation likelihood but reduced test move matching. Full tuning had a smaller test gain in this run. The epoch budgets differ, so this is not a controlled conclusion that one strategy always wins. The default remains final-two-block adaptation. LoRA and learned player embeddings were not tested.

Raw reports: [`maia3-head-100.json`](../services/ml/results/maia3-head-100.json) and [`maia3-full-100.json`](../services/ml/results/maia3-full-100.json).

## Amount of training data

Raw report: [`maia3-data-sweep.json`](../services/ml/results/maia3-data-sweep.json).

This experiment starts with 500 M4rpheus games. It fixes the newest 75 as test games and the preceding 75 as validation games. Training subsets come only from the earlier 350 games. The baseline test move match is 58.65%.

| Training games | Training moves | Personal test top-1 | Test NLL |
|---|---:|---:|---:|
| 50 | 1,337 | 60.37% | 1.235 |
| 100 | 2,921 | 60.99% | 1.211 |
| 250 | 7,121 | 61.03% | 1.177 |

These runs used three epochs and final-two-block adaptation. Training took about 22, 34, and 63 seconds in this local run. More data improved likelihood, while top-1 gains flattened. One player cannot establish a minimum useful history for everyone. Sweeps at 500, 1,000, and full-history training counts remain unmeasured.

## Export, latency, and quality

The FP32 ONNX file is 21,133,763 bytes. Across the three main runs, each export checked 128 validation positions. All checked most-likely legal moves agreed. Maximum absolute legal-logit error was below 0.00002.

Native Maia single-position median latency was roughly 4 ms. CPU ONNX was roughly 4–5 ms in the final comparison. These are local measurements on macOS arm64 with four inference threads. Concurrent development tasks can affect latency. Browser tests verify working inference, not a controlled browser latency benchmark.

Peak RSS in the JSON is the cumulative process high-water mark. It includes data, prior models, and training allocations. It is not isolated per-model memory consumption. Do not subtract these values to estimate model memory.

Each quality comparison uses the same 32 seeded test positions, Stockfish with one thread and 10,000 nodes per search, and a 200-centipawn blunder threshold. Search state resets before every reference measurement. The human reference is identical across model variants. Sampling uses the learned distribution and calibrated temperature; engine evaluations never change sampled moves.

The sample is too small to establish matching blunder rates or playing strength. Fine-tuning can improve move likelihood while worsening sampled move quality. The raw reports retain both outcomes. No Elo improvement is claimed.

The preliminary 150-game baseline reports remain available in [`maia3-resnet-baseline.json`](../services/ml/results/maia3-resnet-baseline.json) and [`maia3-pretrained.json`](../services/ml/results/maia3-pretrained.json). They use different holdouts and must not be mixed with the 100-game comparison. They also require the same pretraining-overlap caution.

## Reproduction

From `services/ml`, provision the pinned checkpoint as described in [setup](maia3.md#local-setup). Use a read-only database containing the public games and the existing ResNet checkpoints.

```bash
uv run python -m skewer_ml.human_compare \
  --players 1087 6545 986 --games 100 \
  --checkpoint runs/maia3/maia3-5m.pt --epochs 3 --strategy last2 \
  --out results/maia3-four-models-100.json

uv run python -m skewer_ml.human_compare \
  --players 1087 --games 100 --strategy head --epochs 3 \
  --checkpoint runs/maia3/maia3-5m.pt --out results/maia3-head-100.json

uv run python -m skewer_ml.human_compare \
  --players 1087 --games 100 --strategy full --epochs 2 \
  --checkpoint runs/maia3/maia3-5m.pt --out results/maia3-full-100.json

uv run python -m skewer_ml.maia_sweep \
  --player 1087 --checkpoint runs/maia3/maia3-5m.pt \
  --train-games 50 100 250 --epochs 3 --out results/maia3-data-sweep.json
```

Player IDs refer to the local database, not platform account identifiers. Resolve those IDs for another database. The first comparison saves game snapshots under `runs/maia3/datasets`. Later runs reuse them. Preserve those snapshots to reproduce the exact sample after public archives change. Their game manifests and hashes are included in the reports. Datasets and model files stay outside Git.

To verify real browser inference with a local personal export:

```bash
cd ../../apps/web
MAIA3_ONNX=/absolute/path/to/personal.onnx \
MAIA3_METRICS=/absolute/path/to/metrics.json \
PLAYWRIGHT_PORT=3117 npx playwright test e2e/maia.e2e.ts
```

CI provisions the pinned checkpoint, tests native and export parity, and exports a clearly generic browser fixture. It does not publish model artifacts. The local browser run also tested a trained personal export.
