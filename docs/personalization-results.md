# Personalized human policy results

Study: `study-v2`. Research started December 15, 2026. Validation sections describe development choices.

The frozen selected policies improved final move prediction in all five cohorts compared with calibrated generic Maia-3 5M.
The gains combine larger foundations, training-only historical distributions, and neural adaptation where selected.
Small adapters had mixed results. One 128-dimensional player residual helped Naroditsky much more than the other players.
These findings do not establish exact player simulation or population-wide gains.

## Final evaluation

The frozen study completed once on 150 reserved games and 5,570 target-player moves.
The evaluator started at 2026-12-15 19:07:20 UTC and exited successfully after all five cohorts.
Frozen record SHA-256: `e7ec255d4afd7079d3a58169d25a90938982cdc062474a45c799b983f4c53d3a`.
[Final metrics](../services/ml/results/personalization-final.json) contain every registered comparison and the embedded protocol and frozen choices.

Each selected policy uses 79M and a historical mixture. M4rpheus and Naroditsky also use last-two neural tuning.
The other three use the generic 79M foundation. Validation NLL fixed these choices before final labels were evaluated.
The table compares each selection with calibrated generic 5M. Top-1 gains include foundation size, history, and any neural adaptation.

| Cohort | Games / moves | Generic 5M top-1 | Selected top-1 | Gain pp [95% paired interval] | Selected NLL | NLL change [95% paired interval] | Selected policy |
| --- | ---: | ---: | ---: | --- | ---: | --- | --- |
| M4rpheus blitz | 30 / 857 | 55.31% | 61.84% | +6.53 [+4.03, +9.57] | 1.1488 | -0.1977 [-0.2489, -0.1505] | 79M last-two + history |
| EricRosen blitz | 30 / 1,165 | 59.74% | 65.32% | +5.58 [+2.71, +8.58] | 0.9949 | -0.2349 [-0.2798, -0.1876] | 79M generic + history |
| Fins blitz | 30 / 1,171 | 58.92% | 67.12% | +8.20 [+5.95, +10.62] | 1.0004 | -0.1865 [-0.2269, -0.1462] | 79M generic + history |
| Naroditsky blitz | 30 / 1,392 | 41.52% | 57.90% | +16.38 [+13.04, +19.17] | 1.1840 | -0.6016 [-0.6594, -0.5423] | 79M last-two + history |
| EricRosen rapid | 30 / 985 | 61.02% | 67.01% | +5.99 [+3.42, +8.69] | 0.9507 | -0.1919 [-0.2287, -0.1584] | 79M generic + history |

All five top-1 intervals exclude zero. All five NLL intervals favor the selected policy.
The paired bootstrap uses 2,000 complete-game resamples and seed 7 for each cohort.
These are separate within-cohort intervals. They do not establish population-wide gains or correct for multiple comparisons.

![Reserved final performance and paired game-bootstrap gains](figures/personalization-final.svg)

Equal-cohort averages rise from 55.30% to 63.84% top-1. Mean NLL changes from 1.3383 to 1.0558.
These descriptive means weight each time-class cohort equally. They do not treat the five cohorts as five independent players.
EricRosen contributes both blitz and rapid. No population confidence interval is attached to these averages.

### Foundation comparisons

Cells show final top-1 / NLL. All generic Maia policies use validation-selected calibration.
Selected policies use the best validation candidate within each foundation, including history where selected.

| Cohort | Generic 5M | Generic 23M | Generic 79M |
| --- | ---: | ---: | ---: |
| M4rpheus blitz | 55.31% / 1.3465 | 57.06% / 1.2975 | 57.64% / 1.2783 |
| EricRosen blitz | 59.74% / 1.2298 | 62.66% / 1.1567 | 61.63% / 1.0949 |
| Fins blitz | 58.92% / 1.1869 | 61.74% / 1.0771 | 63.54% / 1.0734 |
| Naroditsky blitz | 41.52% / 1.7855 | 52.73% / 1.4545 | 55.60% / 1.3383 |
| EricRosen rapid | 61.02% / 1.1425 | 61.73% / 1.0667 | 64.16% / 1.0171 |

| Cohort | Selected 5M | Selected 23M | Selected 79M |
| --- | ---: | ---: | ---: |
| M4rpheus blitz | 59.04% / 1.2228 | 60.21% / 1.1767 | 61.84% / 1.1488 |
| EricRosen blitz | 63.26% / 1.1146 | 66.27% / 1.0505 | 65.32% / 0.9949 |
| Fins blitz | 62.60% / 1.1124 | 65.07% / 1.0059 | 67.12% / 1.0004 |
| Naroditsky blitz | 57.76% / 1.2117 | 56.39% / 1.3030 | 57.90% / 1.1840 |
| EricRosen rapid | 64.06% / 1.0662 | 64.57% / 0.9980 | 67.01% / 0.9507 |

Equal-cohort top-1 averages are 55.30%, 59.18%, and 60.52% for generic 5M, 23M, and 79M.
Their selected variants average 61.34%, 62.50%, and 63.84%.

Paired top-1 changes below compare each selected policy with its same-size calibrated generic neural policy.
The 79M Naroditsky interval crosses zero even though its NLL interval favors the selected policy.

| Cohort | Selected 5M gain pp [95% interval] | Selected 23M gain pp [95% interval] | Selected 79M gain pp [95% interval] |
| --- | --- | --- | --- |
| M4rpheus blitz | +3.73 [+0.58, +7.28] | +3.15 [+1.92, +4.70] | +4.20 [+1.78, +7.13] |
| EricRosen blitz | +3.52 [+1.56, +5.55] | +3.61 [+2.12, +5.22] | +3.69 [+2.31, +5.22] |
| Fins blitz | +3.67 [+2.16, +5.29] | +3.33 [+1.92, +4.79] | +3.59 [+2.40, +4.96] |
| Naroditsky blitz | +16.24 [+12.89, +19.76] | +3.66 [+1.49, +5.88] | +2.30 [-0.24, +4.98] |
| EricRosen rapid | +3.05 [+1.73, +4.65] | +2.84 [+1.51, +4.48] | +2.84 [+1.55, +4.48] |

Most of the overall gain cannot be attributed to fitting personal neural weights alone.

### Neural and history ablation

This table isolates the selected 79M path. Cells show final top-1 / NLL.
Generic + history uses the selected history option for the generic foundation.
Selected neural removes history from the frozen within-foundation choice. Selected complete restores that choice's history.

| Cohort | Generic neural | Generic + history | Selected neural | Selected complete |
| --- | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 57.64% / 1.2783 | 61.03% / 1.1578 | 61.61% / 1.1532 | 61.84% / 1.1488 |
| EricRosen blitz | 61.63% / 1.0949 | 65.32% / 0.9949 | 61.63% / 1.0949 | 65.32% / 0.9949 |
| Fins blitz | 63.54% / 1.0734 | 67.12% / 1.0004 | 63.54% / 1.0734 | 67.12% / 1.0004 |
| Naroditsky blitz | 55.60% / 1.3383 | 58.12% / 1.2566 | 56.61% / 1.2373 | 57.90% / 1.1840 |
| EricRosen rapid | 64.16% / 1.0171 | 67.01% / 0.9507 | 64.16% / 1.0171 | 67.01% / 0.9507 |

Generic 79M plus history averages 63.72% top-1 and 1.0721 NLL. The selected complete policy averages 63.84% and 1.0558.
M4rpheus tuning improves both final metrics beyond generic 79M plus history.
Naroditsky tuning lowers NLL from 1.2566 to 1.1840 but lowers top-1 from 58.12% to 57.90%.
This tradeoff follows the registered NLL objective. It does not establish an accuracy gain from that neural adaptation.
The other three selected policies contain no neural adaptation. Their improvement within 79M comes from historical mixing.

| Cohort | Repeated moves | Repeated top-1: 5M → selected | Novel moves | Novel top-1: 5M → selected |
| --- | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 148 | 58.11% → 81.08% | 709 | 54.72% → 57.83% |
| EricRosen blitz | 170 | 54.71% → 80.00% | 995 | 60.60% → 62.81% |
| Fins blitz | 169 | 53.25% → 79.29% | 1002 | 59.88% → 65.07% |
| Naroditsky blitz | 177 | 36.72% → 74.58% | 1215 | 42.22% → 55.47% |
| EricRosen rapid | 121 | 52.89% → 77.69% | 864 | 62.15% → 65.51% |

Repeated keys use the complete training history. Novel means unseen under that board key, not an unseen game or full decision context.
Novel gains also include the larger foundation. The lookup itself returns the neural policy when no training key matches.
The report does not attribute novel gains to historical memorization.
Against generic 79M, novel top-1 changes are +0.42 points for M4rpheus, zero for three cohorts, and −0.08 for Naroditsky.
Naroditsky novel top-1 changes from 55.56% to 55.47%. This does not support improved unseen-position accuracy from its neural tuning.
Subgroup reports provide move counts but no group game counts or paired subgroup intervals. Treat these differences as descriptive.

### Other policy metrics

The selected complete policies produce these final metrics. Full per-phase metrics and counts remain in the JSON.

| Cohort | Top-3 | Top-5 | MRR | Brier | ECE |
| --- | ---: | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 85.88% | 93.47% | 0.7524 | 0.5097 | 0.0382 |
| EricRosen blitz | 90.21% | 95.45% | 0.7819 | 0.4487 | 0.0445 |
| Fins blitz | 90.35% | 96.33% | 0.7945 | 0.4651 | 0.0457 |
| Naroditsky blitz | 87.00% | 94.83% | 0.7340 | 0.5427 | 0.0356 |
| EricRosen rapid | 91.47% | 96.45% | 0.7958 | 0.4491 | 0.0326 |

M4rpheus calibration error worsens from 3.45% with generic 5M to 3.82% with the selected policy.
Better move matching and NLL therefore do not imply uniform calibration gains.

### Compact and context experiments

These candidates were also selected on validation before final evaluation. Compact candidates use 5M plus complete training history.
Their gains therefore measure the combined compact-adapter and history policy, not the adapter alone.

| Cohort | Compact variant | Top-1 / NLL | Top-1 gain pp [95% interval] | NLL change [95% interval] |
| --- | --- | ---: | --- | --- |
| M4rpheus blitz | `lora4-100-full-history` | 59.74% / 1.2188 | +4.43 [+2.73, +6.50] | -0.1277 [-0.1725, -0.0890] |
| EricRosen blitz | `player128-100-full-history` | 63.26% / 1.1146 | +3.52 [+1.56, +5.55] | -0.1152 [-0.1516, -0.0808] |
| Fins blitz | `player128-100-full-history` | 62.60% / 1.1124 | +3.67 [+2.16, +5.29] | -0.0746 [-0.1091, -0.0441] |
| Naroditsky blitz | `player128-100-full-history` | 57.76% / 1.2117 | +16.24 [+12.89, +19.76] | -0.5738 [-0.6321, -0.5198] |
| EricRosen rapid | `lora4-100-full-history` | 64.06% / 1.0662 | +3.05 [+1.73, +4.65] | -0.0763 [-0.1089, -0.0500] |

| Cohort | Context variant | Top-1 / NLL | Top-1 gain pp [95% interval] | NLL change [95% interval] |
| --- | --- | ---: | --- | --- |
| M4rpheus blitz | `context-no-time-100` | 55.66% / 1.3333 | +0.35 [-0.85, +1.71] | -0.0132 [-0.0221, -0.0050] |
| EricRosen blitz | `context-no-time-100` | 59.40% / 1.2304 | -0.34 [-1.43, +0.74] | +0.0006 [-0.0084, +0.0090] |
| Fins blitz | `context-100` | 58.92% / 1.1869 | +0.00 [+0.00, +0.00] | +0.0000 [+0.0000, +0.0000] |
| Naroditsky blitz | `context-no-time-100` | 41.52% / 1.7719 | +0.00 [-1.41, +1.42] | -0.0137 [-0.0220, -0.0057] |
| EricRosen rapid | `context-no-time-100` | 61.22% / 1.1435 | +0.20 [-0.62, +1.10] | +0.0010 [-0.0063, +0.0079] |

All compact-policy intervals favor their combined policies over generic 5M. They do not compare the adapter against generic 5M plus history.
Context provides no clear top-1 gain. Fins retains the unchanged generic policy.
Small context NLL gains for M4rpheus and Naroditsky do not establish broad context modeling.
Naroditsky compact policy reaches 57.76% top-1 and 1.2117 NLL, near the selected 79M policy at 57.90% and 1.1840.
No paired compact-versus-79M interval was registered. This near tie cannot prove equivalence.

### ResNet diagnostics

The old ResNet has different inputs and documented pretraining through November 2026.
Its generic row keeps the existing policy. Its personal row uses validation selection and calibration before final evaluation.
Possible overlap flags apply to both rows and prevent a clean causal architecture comparison.

| Cohort | ResNet generic top-1 / NLL | ResNet personal top-1 / NLL | Pretraining overlap possible |
| --- | ---: | ---: | --- |
| M4rpheus blitz | 40.96% / 2.0153 | 44.46% / 1.9274 | yes |
| EricRosen blitz | 37.08% / 2.1391 | 37.17% / 2.1380 | no under documented cutoff |
| Fins blitz | 39.11% / 1.9971 | 40.56% / 1.9878 | yes |
| Naroditsky blitz | 34.84% / 2.1685 | 34.84% / 2.1439 | yes |
| EricRosen rapid | 36.65% / 2.1347 | 37.87% / 2.1084 | yes |

Naroditsky retained generic ResNet weights. All ResNet numbers remain diagnostic even where the date check does not flag overlap.

### Post-hoc move quality

Stockfish 19 measures the same 32 sampled positions per cohort. Each policy samples one move per position with seed 7.
Cells show mean centipawn loss / frequency of losses at least 200 centipawns.

| Cohort | Recorded human | Sampled generic 5M | Sampled selected |
| --- | ---: | ---: | ---: |
| M4rpheus blitz | 58.72 cp / 3.12% | 97.50 cp / 12.50% | 92.44 cp / 15.62% |
| EricRosen blitz | 22.94 cp / 0.00% | 66.88 cp / 9.38% | 42.72 cp / 3.12% |
| Fins blitz | 51.47 cp / 6.25% | 27.38 cp / 3.12% | 27.56 cp / 6.25% |
| Naroditsky blitz | 28.84 cp / 0.00% | 132.34 cp / 18.75% | 75.44 cp / 6.25% |
| EricRosen rapid | 29.62 cp / 0.00% | 42.06 cp / 3.12% | 40.44 cp / 3.12% |

Selected move-match gains do not reproduce human error frequencies. M4rpheus selected samples have more blunders than generic samples in this diagnostic.
Fins selected samples also have more blunders, while EricRosen rapid has the same frequency.
Thirty-two positions and one seed cannot establish a behavioral distribution. Phase groups are smaller still.
These measurements did not alter the frozen policy. Stockfish never selected, corrected, or filtered practice moves.

## Evidence and scope

- [Upstream research](personalization-upstream.md) records pinned upstream sources, checkpoint revisions, architecture, training dates, and licensing.
- [Methodology audit](personalization-audit.md) records the old benchmark limitations and the required safeguards.
- [Baseline reproduction](../services/ml/results/personalization-baseline-reproduction.json) reproduces six old generic ResNet/Maia measurements exactly.
- [Validation reports](../services/ml/results/personalization-validation.json) preserve each candidate and its metrics.
- [Foundation measurements](../services/ml/results/personalization-foundations.json), [history scaling](../services/ml/results/personalization-history-scaling.json), and [browser checks](../services/ml/results/personalization-browser.json) provide engineering evidence.

The old 100-game, 500-game, and strategy comparisons are development evidence. They do not supply fresh final tests.
The new study reserves five player/time-class cohorts. Each has 30 validation games and 30 final games.
The table uses UTC dates from the protocol. It does not read final move labels.

| Cohort | Training games | Validation games / moves | Validation dates | Reserved final dates |
| --- | ---: | ---: | --- | --- |
| M4rpheus blitz | 1,438 | 30 / 952 | 2026-10-15 to 2026-10-19 | 2026-10-19 to 2026-10-25 |
| EricRosen blitz | 1,815 | 30 / 1,025 | 2026-11-27 to 2026-12-01 | 2026-12-01 to 2026-12-02 |
| Fins blitz | 1,910 | 30 / 1,109 | 2025-09-26 to 2026-02-16 | 2026-02-16 to 2026-11-21 |
| Naroditsky blitz | 1,936 | 30 / 1,575 | 2025-10-18 to 2025-10-18 | 2025-10-18 to 2025-10-18 |
| EricRosen rapid | 208 | 30 / 1,072 | 2026-08-14 to 2026-11-01 | 2026-11-01 to 2026-11-28 |

All reserved final games follow the documented July 2025 Maia-3 training endpoint.
This date check does not independently reconstruct checkpoint corpus membership.
Returning-player final games are fresh retrospective holdouts. They can predate later inspected development games.
Fins and Naroditsky add new-player cohorts. EricRosen rapid adds a separate time-class cohort, not a fifth independent player.
Most players have high ratings. The sample does not represent the full rating range.

## Method and safeguards

Complete games form chronological partitions. Duplicate full move sequences are removed, and timestamp ties stay together.
The reservation audit checked final fingerprints against development games across all cohorts. It found zero conflicts and 150 unique final games.
Versioned content hashes cover consumed fields. Serialized file hashes protect the complete snapshots.
The frozen record pins policy source, checkpoint hashes, validation choices, and candidate artifacts.
The final evaluator creates an exclusive consumption receipt before it reads labels.

The model replays both players' moves and predicts only the target player's move.
Maia-3 receives eight boards and both rating inputs. Legal masking includes promotion moves.
Malformed games contribute no partial rows. Outcomes and after-move clocks never enter policy features.
The context experiment disables clocks. The data path retains separate prediction-time clock metadata for future work.

Each candidate uses the same cohort validation games. Temperature calibration precedes historical mixing.
The generic calibrated policy remains a candidate. Validation NLL chooses epochs, calibration, history options, and the selected method.
The 0.0001 acceptance margin prevents numerical ties. It does not measure a practical or statistically established gain.
Repeated selection on 30 games can overfit. A single seed and bounded search do not measure seed variability.

Metrics include top-1, top-3, top-5, NLL, mean reciprocal rank, multiclass Brier score, and expected calibration error.
NLL is the mean negative log probability of the recorded move. Lower NLL is better.
The evaluator also reports opening, middlegame, endgame, repeated, and novel position groups.
Paired game bootstraps resample the same complete games for both policies. Absolute intervals alone do not prove a difference.
Group counts can be small. This report does not infer general benefits from a tiny group.
Color and rating subgroups, equal-player uncertainty, and isolated memory remain unmeasured in the saved benchmark reports.

## Generic foundations on validation

These calibrated generic policies use no historical mixture. Larger sizes change the full upstream preset, including GAB structure.

| Cohort | 5M top-1 / NLL | 23M top-1 / NLL | 79M top-1 / NLL |
| --- | ---: | ---: | ---: |
| M4rpheus blitz | 55.15% / 1.3337 | 56.83% / 1.2942 | 57.77% / 1.2834 |
| EricRosen blitz | 60.29% / 1.1394 | 63.41% / 1.0464 | 63.02% / 1.0229 |
| Fins blitz | 60.87% / 1.1187 | 64.29% / 1.0276 | 65.37% / 0.9727 |
| Naroditsky blitz | 44.57% / 1.7167 | 50.60% / 1.4779 | 52.57% / 1.3940 |
| EricRosen rapid | 56.53% / 1.2093 | 61.75% / 1.0992 | 62.13% / 1.0730 |

![Generic foundation move prediction on fixed validation games](figures/personalization-foundations.svg)

## Training-only historical policy

The historical policy counts the target player's moves at a position. A neural Dirichlet prior smooths the distribution.
Validation selects prior strength from 1, 4, 16, and 64, with complete neural fallback as another option.
Unseen positions return the neural policy. Keys include pieces, side to move, castling, and legal en passant rights.
These keys do not include the full repetition or board history. Matching keys do not prove identical decision context.

The search compares all training games, the latest 100 games, 180-day recency weighting, and nearby-rating history.
All history rows come from training games. The browser receives a separate historical artifact.
The following NLL values include each foundation's selected history option.

| Cohort | 5M + history | 23M + history | 79M + history |
| --- | ---: | ---: | ---: |
| M4rpheus blitz | 1.2207 (rating150) | 1.1803 (rating150) | 1.1710 (rating150) |
| EricRosen blitz | 1.0392 (all) | 0.9511 (all) | 0.9328 (all) |
| Fins blitz | 1.0205 (all) | 0.9363 (all) | 0.8824 (recency180) |
| Naroditsky blitz | 1.6205 (all) | 1.4243 (all) | 1.3309 (all) |
| EricRosen rapid | 1.1554 (all) | 1.0463 (all) | 1.0210 (all) |

This component mainly helps recurring positions. It does not establish new-position learning.
History does not change the generic policy on unseen keys. Calibration can still change its probabilities.

## Fixed-holdout history scaling

All rows use the same calibrated 5M prior and the same 30 validation games for each cohort.
Counts select the most recent training games. Values below are validation NLL, not independent test scores.

| Cohort | 20 | 50 | 100 | 250 | 500 | 1,000 | All available |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 1.2536 | 1.2425 | 1.2374 | 1.2241 | 1.2227 | 1.2313 | 1.2232 (1,438) |
| EricRosen blitz | 1.1068 | 1.1070 | 1.0863 | 1.0632 | 1.0538 | 1.0485 | 1.0392 (1,815) |
| Fins blitz | 1.0771 | 1.0682 | 1.0406 | 1.0188 | 1.0168 | 1.0197 | 1.0205 (1,910) |
| Naroditsky blitz | 1.7068 | 1.6981 | 1.6810 | 1.6728 | 1.6365 | 1.6297 | 1.6205 (1,936) |
| EricRosen rapid | 1.2031 | 1.1919 | 1.1641 | insufficient | insufficient | insufficient | 1.1554 (208) |

![Historical policy learning curves on fixed validation games](figures/personalization-history-scaling.svg)

More history did not always help. M4rpheus improved through 500 games, then had worse NLL with 1,000 games.
Fins also improved through 500 games, then had worse NLL with older history.
Every 2,000-game and 5,000-game request lacked enough history. Rapid also lacked 250, 500, and 1,000 games.
All-history JSON sizes ranged from 502,015 bytes for rapid to 5,759,053 bytes for Naroditsky.
These sizes describe serialized history only. They exclude the neural model and browser runtime.

## Fixed-holdout neural data scaling

This separate learning curve fits the 5M last-two policy on M4rpheus training games.
Every run uses the same 30 validation games, two epochs, and seed 7.
Values include temperature calibration and exclude history. The calibrated generic baseline is 55.15% top-1 and 1.3337 NLL.

| Training games | Validation top-1 | Validation NLL | Training seconds |
| ---: | ---: | ---: | ---: |
| 20 | 55.67% | 1.3098 | 15.12 |
| 50 | 57.14% | 1.2694 | 22.35 |
| 100 | 56.41% | 1.2598 | 19.74 |
| 250 | 57.98% | 1.2363 | 56.77 |
| 500 | 60.19% | 1.1955 | 120.88 |
| 1,000 | 59.14% | 1.2042 | 207.16 |
| 1,438 | 59.24% | 1.2127 | 279.83 |

Five hundred games had the best measured top-1 and NLL in this neural curve.
One thousand games and all 1,438 games cost more time and had worse validation NLL.
The 20-game model already improved NLL over the generic baseline, but its gain does not establish a reliable deployment threshold.
These measurements do not define a universal data requirement. History coverage, player behavior, and validation uncertainty differ across cohorts.
The historical curve above measures a different component. Its gains cannot be attributed to neural training.
Timings ran alongside other work, so small timing differences do not establish a scaling law.

## Adapters, partial tuning, and context

Partial tuning updates the last two transformer blocks and the policy head.
Rank-4 LoRA updates 17,424 parameters in 5M. The compact adapter file has 74,995 bytes.
The player residual updates 128 parameters through the pretrained rating input. Its compact file has 2,657 bytes.
Merged deployment checkpoints still contain the full foundation. Compact storage does not make inference use a 128-parameter model.
Neither method replicates Maia4All population enrichment, prototype matching, or player-conditioned population training.
Rank-8 LoRA support exists, but this study has no reported rank-8 run.

The neural adaptation experiments use 100 games, two epochs, and seed 7. Context uses ten epochs.
Values exclude history and include validation temperature calibration.

| Cohort | Generic NLL | Last-two NLL | Rank-4 NLL | Player-128 NLL | Context NLL | Context without time NLL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 1.3337 | 1.2598 | 1.3201 | 1.3241 | 1.3266 | 1.3239 |
| EricRosen blitz | 1.1394 | 1.1394 | 1.1322 | 1.1341 | 1.1394 | 1.1347 |
| Fins blitz | 1.1187 | 1.1187 | 1.1191 | 1.1187 | 1.1187 | 1.1187 |
| Naroditsky blitz | 1.7167 | 1.4509 | 1.5832 | 1.2742 | 1.7027 | 1.7021 |
| EricRosen rapid | 1.2093 | 1.2093 | 1.2029 | 1.2093 | 1.2081 | 1.2062 |

The player residual improved Naroditsky NLL from 1.7167 to 1.2742 on validation.
It retained the generic weights for Fins and EricRosen rapid. Other gains were small and did not hold across every cohort.
A training acceptance flag can precede calibration. It does not prove improvement over a calibrated generic policy.

The larger last-two runs also use 100 games, two epochs, and seed 7.
They update 5,821,248 parameters in 23M and 20,554,560 parameters in 79M.
Values include calibration and exclude history. Training time excludes validation inference and export.

| Cohort | 23M top-1 / NLL | 23M seconds | 79M top-1 / NLL | 79M seconds |
| --- | ---: | ---: | ---: | ---: |
| M4rpheus blitz | 56.93% / 1.2153 | 64.19 | 60.08% / 1.1868 | 203.64 |
| EricRosen blitz | 63.41% / 1.0464 | 69.92 | 64.49% / 1.0202 | 189.96 |
| Fins blitz | 62.76% / 1.0255 | 74.30 | 66.37% / 0.9543 | 202.59 |
| Naroditsky blitz | 52.63% / 1.3533 | 83.27 | 53.84% / 1.2684 | 229.54 |
| EricRosen rapid | 61.75% / 1.0992 | 52.74 | 62.13% / 1.0730 | 152.82 |

23M retained the generic policy for EricRosen blitz and rapid. 79M retained it for rapid.
Fins 23M improved NLL from 1.0276 to 1.0255 but reduced top-1 from 64.29% to 62.76%.
M4rpheus 79M improved NLL from 1.2834 to 1.1868. Naroditsky 79M improved it from 1.3940 to 1.2684.
Neural adaptation does not always beat a generic model plus complete history.
For example, M4rpheus generic 79M plus history has 1.1710 NLL, below the 100-game tuned mixture at 1.1820.
A full-history hybrid controls that history-budget difference. Final selection compares complete candidate reports.

The context residual has 198 parameters. It combines phase and time-control features with legal move descriptions.
It uses 100 games, ten epochs, and no clock feature. Removing explicit time-control features improved NLL in four cohorts. Fins tied because both fits retained the generic policy.
Separate blitz and rapid cohorts do not establish whether a shared context model would help.
Context and compact adapter results remain research evidence. Historical mixing has the browser integration.

Training times include model adaptation, but exclude import and foundation downloads.
The five 5M last-two runs took 19.7–70.4 seconds. Rank-4 took 18.6–39.1 seconds. Player-128 took 31.2–50.0 seconds.
The per-candidate validation files record every completed run. The generated validation JSON collects those reports.
A full-history hybrid can combine a model fitted on 100 games with all training history.
Its validation report records both the parent candidate and the complete history manifest.

## Complete-history hybrids and validation choices

The completed search contains 87 validated candidates, including 31 complete-history hybrids.
Each hybrid keeps its fitted neural checkpoint and adds history from every training game in that cohort.
It reuses the parent temperature and selects historical prior strength on the same validation games.
This comparison separates the neural training budget from the history budget.
The report records the parent candidate and complete history manifest for each hybrid.

| Cohort | Best 5M variant / NLL | Best 23M variant / NLL | Best 79M variant / NLL |
| --- | --- | --- | --- |
| M4rpheus blitz | `last2-500` / 1.1864 | `generic` / 1.1803 | `last2-100-full-history` / 1.1683 |
| EricRosen blitz | `player128-100-full-history` / 1.0341 | `generic` / 0.9511 | `generic` / 0.9328 |
| Fins blitz | `generic` / 1.0205 | `generic` / 0.9363 | `generic` / 0.8824 |
| Naroditsky blitz | `player128-100-full-history` / 1.2460 | `last2-100-full-history` / 1.3253 | `last2-100-full-history` / 1.2442 |
| EricRosen rapid | `lora4-100-full-history` / 1.1492 | `generic` / 1.0463 | `generic` / 1.0210 |

Here, `generic` includes its selected historical mixture. It does not mean the neural-only generic policy.
The minimum validation NLL selects 79M for every cohort. It selects partial tuning for M4rpheus and Naroditsky.
The other three cohorts select generic 79M plus history. These are validation choices, not final findings.
Naroditsky player-128 plus complete history reaches 1.2460 NLL, close to the selected 79M hybrid at 1.2442.
That small validation gap does not prove the larger model is practically better for that player.
For M4rpheus, 79M tuning plus 100-game history had 1.1820 NLL. Complete history improved it to 1.1683.
For EricRosen blitz, the 79M tuned hybrid had 0.9643 NLL, worse than generic plus selected history at 0.9328.
Complete history therefore does not make every neural adaptation useful.

## Foundation size, export, and native cost

Hardware: Apple M5, 24 GiB unified memory, ten logical CPUs. PyTorch 2.15.0 and ONNX Runtime 1.32.0.
Timings ran alongside local work. They are engineering measurements, not isolated hardware performance claims.
Forward timings use preencoded tensors, two warmups, and five repetitions. They exclude feature encoding and download.
PyTorch CPU used two threads. ONNX Runtime CPU used four threads.

| Foundation | Parameters | Checkpoint MB | FP32 ONNX MB | INT8 MB | CPU batch-1 ms | MPS batch-1 ms | ORT FP32 batch-1 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| maia3-5m | 5,230,084 | 20.97 | 21.13 | 6.77 | 5.95 | 9.28 | 4.71 |
| maia3-23m | 22,936,580 | 91.80 | 91.18 | 25.24 | 11.98 | 13.27 | 9.87 |
| maia3-79m | 78,899,716 | 315.65 | 311.88 | 80.64 | 36.12 | 11.98 | 21.49 |

MB means decimal megabytes. Batch-8 CPU forward medians were 22.04, 45.36, and 137.52 ms for 5M, 23M, and 79M.
Batch-8 MPS medians were 9.59, 15.96, and 48.27 ms.
Native source parity checked 12 positions per model, including promotions, castling, and en passant. Legal logits matched exactly.
FP32 ONNX preserved every top choice on 100 validation positions per model.
Mean distribution total variation ranged from 0.00000100 to 0.00000227.
This narrow parity check does not prove every input state or sampled game has identical behavior.

Dynamic INT8 reduced size but changed top choices on zero, one, and two of 100 positions respectively.
Its mean total variation ranged from 0.0133 to 0.0203. INT8 remains experimental and lacks browser verification.
Cumulative process peak RSS reached 0.85, 1.61, and 3.23 GB during the foundation sweep.
Those values are process high-water marks, not isolated model memory. CUDA, other CPUs, and physical mobile devices were not measured.
No paid compute was used. Dollar costs and production concurrency were not measured.

## Browser evidence

Playwright Chromium ran real FP32 23M and 79M ONNX bytes in desktop and mobile emulation.
Each size passed four checks: desktop/mobile, with/without historical mixing.
The checks verified a legal reply, no Stockfish request, an ignored dominant opening override, PGN export, and no horizontal overflow.
The historical fixture produced its expected reply. Models stayed outside public assets.
Individual test times were 2.14–2.35 seconds for 23M and 2.86–3.28 seconds for 79M.
These totals include browser startup, application work, model transfer, and assertions. They are not inference latency.

The first harness failed all eight larger-model checks because DevTools rejected a base64 message above 104,857,600 bytes.
Serving the same bytes through a local HTTP redirect removed that harness transport failure. Both sizes then passed all four checks.
The fixture metadata still labels 5M. The report hashes and byte counts identify the actual larger models.
Mobile emulation on macOS is not physical iOS Safari. These tests cover one starting-position reply, not sustained games or memory growth.

## Behavioral fidelity and limits

The human policy samples the legal neural/historical distribution. Stockfish does not select, correct, or filter its moves.
Post-hoc quality measurements use Stockfish independently after policy selection.
They sample one move at up to 32 positions, seed 7, and 10,000 nodes per analysis.
A 200-centipawn threshold defines the reported blunder frequency. This is a small diagnostic, not a stable blunder distribution.
The engine resets search state for each reference and sampled move.

Move matching does not establish strategic style, clock use, off-policy game behavior, or an exact personal replica.
Long simulated games diverge from recorded positions. This study does not measure those trajectories.
The old ResNet has a documented November 2026 training endpoint, so overlapping cohorts need an explicit pretraining caveat.
Its final comparisons are diagnostic and cannot establish a clean architecture ranking against Maia-3.
Production uses historical mean ratings, while benchmarks can use recorded per-game ratings. That conditioning mismatch remains unmeasured.

## Reproduction and resume

Run these commands from the repository root. Checkpoint access and local snapshots are required.
Snapshots and weights are local artifacts under ignored run directories. They are not published with this report.
The protocol records local IDs, source fields where available, exact dates, and hashes. It is not a portable public dataset release.

```bash
uv run --directory services/ml python -m skewer_ml.foundation_benchmark --checkpoints runs/maia3 --validation runs/personalization/study-v2/1087-blitz/validation.json
uv run --directory services/ml python -m skewer_ml.research_develop --models maia3-5m --train-sizes 100 --strategies last2 lora4 player128
uv run --directory services/ml python -m skewer_ml.research_develop --models maia3-23m maia3-79m --train-sizes 100 --strategies last2
uv run --directory services/ml python -m skewer_ml.research_develop --models maia3-5m --cohorts 1087-blitz --train-sizes 20 50 250 500 1000 1438 --strategies last2
uv run --directory services/ml python -m skewer_ml.research_scaling
uv run --directory services/ml python -m skewer_ml.research_context
uv run --directory services/ml python -m skewer_ml.research_hybrid
uv run --directory services/ml --with matplotlib python -m skewer_ml.research_report
```

Plot generation needs the optional `matplotlib` package. The command above supplies it without changing project dependencies.
A plain report command failed because this optional package was absent. The command with `--with matplotlib` succeeded.

These development commands require an unfrozen study. After freeze, use a new study for further method changes.
Do not recreate an existing protocol over reserved files. Cache identities must match consumed inputs and pinned checkpoints.
Training resumes validate configuration, data, features, foundation, and RNG state.
Old checkpoints from before strict identity checks intentionally cannot resume. Do not bypass those checks.

After all development choices and checks pass, freeze and evaluate once:

```bash
uv run --directory services/ml python -m skewer_ml.research_final freeze
uv run --directory services/ml python -m skewer_ml.research_final evaluate
uv run --directory services/ml --with matplotlib python -m skewer_ml.research_report
```

Never delete `final-consumed.json` to tune or repeat the same final study.
A failed final run needs an explicit audit. Preserve the receipt, error, and any partial report.
The browser evidence used a temporary HTTP harness. The checked-in browser tests provide the repeatable 5M control.
The larger-browser JSON records that harness and its limitations, not a permanent larger-model fixture.

## Verification

- ML: 233 tests passed with the pinned 5M checkpoint and isolated PostgreSQL databases. Ruff passed.
- ML export tests emitted 23 existing ONNX tracing and deprecation warnings.
- API: the complete race suite, vet, gofmt check, and generated opening checks passed.
- Web: typecheck, lint, 91 unit tests, and production build passed.
- Browser: 28 standard tests and four real Maia tests passed.
- Assistant: 62 tests, Ruff, and the 25-case fake evaluator passed.

The first ML run targeted a nonexistent database and produced 35 setup errors.
The corrected run used isolated databases and passed. The missing optional plot dependency was also corrected as described above.
The larger-model browser transport failures were harness errors. Their corrected runs passed as recorded in the browser section.
No local verification failures remain. [GitHub CI for the published implementation](https://github.com/kwyj1bo/skewer/actions/runs/49625035689) checks commit `547a8ed` on `main`.

## Licensing and deployment

Maia-3 source uses AGPL-3.0. Weight redistribution terms still need clarification.
This work does not change the repository license, publish model artifacts, or remove deployment gates.
See [licensing and deployment](maia3.md#licensing-and-deployment-boundary) before serving or distributing a derived model.
Lichess game data and openings have their own terms. Public availability does not replace a data or weight license review.
