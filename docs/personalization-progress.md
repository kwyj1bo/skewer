# Personalized human policy research progress

**Study complete and pushed to GitHub `main`.** The final evaluation ran once on 150 games and 5,570 moves. All 233 ML tests and the application checks passed. The implementation and results were published at `547a8ed`. Future runs must verify the remote commit and CI, then stop. Do not train more candidates or repeat this final study.

## Starting state

- Start: clean `main` at `0fe2b17`.
- Hardware: Apple M5, 24 GiB unified memory, 10 logical CPUs. PyTorch 2.15 reports MPS available.
- Existing results are development evidence. Reserve new final games before comparing candidates.
- Stockfish cannot select, correct, or filter human policy moves.
- Keep the license gate. Do not distribute weights or change the repository license.
- User requested independent agent research and review. Agents cover upstream research, methodology, and historical policy.

## Roadmap

1. Audit source, data, job integration, and export. Verify upstream sizes, weights, inputs, and licenses.
2. Snapshot public histories through read-only transactions. Exclude previously archived games from new final sets.
3. Lock chronological training, validation, and final manifests. Keep final moves unused until selection freezes.
4. Support explicit foundation presets. Measure feasible 5M, 23M, and 79M inference, costs, and upstream parity.
5. Evaluate train-only historical distributions and confidence-weighted mixtures.
6. Compare fixed-holdout training amounts, partial tuning, and compact adapters. Prototype conditioning with appropriate training.
7. Select by validation NLL. Report novel-position tradeoffs. Integrate supported improvements into queued training and browser inference.
8. Freeze candidates. Evaluate final games once. Generate results, charts, checks, and independent review.
9. Make incremental commits. The December 16 scheduled continuation authorizes pushing the completed work to GitHub `main`.

## Experimental rules

- Human moves provide policy supervision. Outcomes never enter policy context.
- Complete, deduplicated games and chronological boundaries. Keep timestamp ties together.
- Scaling comparisons share holdouts. Record seeds, hashes, costs, failures, and skipped experiments.
- Use paired game bootstrap for deltas. Absolute model intervals do not prove a significant difference.
- Bounded local jobs only. No paid infrastructure or large corpus downloads.

## Initial findings

- Existing database contains more histories than the previous benchmark, including rapid games.
- Official 23M and 79M checkpoints are about 92 MB and 316 MB. Research agent verified hashes and revisions.
- Existing measured data cover three blitz players. Broader rating coverage is still limited.
- The initial next step was to reserve fresh datasets and build configurable foundation loading. Both are complete.

## Resume

Read this file, `docs/personalization-audit.md`, and `docs/personalization-upstream.md`.
Check `git status --short` before edits. Untracked datasets and weights belong under `services/ml/runs/personalization`.
Never rerun consumed final games to choose a new model. Record a new study instead.

## Implemented and measured

- Reproduced all six generic ResNet/Maia measurements from the old three-player snapshots exactly.
- Reserved study-v2: five player/time-control cohorts, 30 validation and 30 final games each. Returning-player finals are fresh retrospective holdouts. New-player cohorts reduce that development-history limitation.
- Checked global final-versus-development fingerprint intersections: zero in all five cohorts.
- Verified all three official checkpoints by SHA-256. Native parity passed 12 positions per model. FP32 ONNX preserved top choices on 100 validation positions per size.
- INT8 reduced size but changed up to two choices per 100 positions. It remains experimental.
- Added training-only Bayesian historical distributions, recency weighting, calibrated mixtures, and repeated-versus-novel benchmark groups.
- Added rank-4/rank-8 LoRA and a 128D residual through the pretrained rating input. These are prototypes, not a replicated Maia4All population model.
- Added a context residual and time-control ablation. Explicit time-control features did not improve validation NLL in the tested separate cohorts.
- Added whole-input dataset hashes, prediction-time clock metadata, strict resume identities, stopped-resume handling, and RNG checkpoints.
- Integrated historical artifacts with the queue, gated API, and browser. Calibration precedes mixing. Stockfish is absent from move selection.
- Independent review reproduced and fixed resume provenance and frozen-artifact integrity defects. It also required comparison against a calibrated generic baseline.
- Initial full ML verification: 212 tests passed with the official checkpoint and isolated PostgreSQL databases. Existing ONNX tracing/deprecation warnings remain.

## Commands and state at interruption

From the repository root, use `uv run --directory services/ml ...`.

- Official foundation validation: complete. Reports are under `services/ml/runs/personalization/study-v2/*/maia3-*/generic`.
- Small adapters: `python -m skewer_ml.research_develop --models maia3-5m --train-sizes 100 --strategies last2 lora4 player128`.
- Larger partial tuning: `python -m skewer_ml.research_develop --models maia3-23m maia3-79m --train-sizes 100 --strategies last2`.
- Historical scaling: `python -m skewer_ml.research_scaling`.
- Context ablation: `python -m skewer_ml.research_context`.
- Logs: `services/ml/runs/personalization/develop-adapters.log`, `develop-larger.log`, `scaling.log`, and `all-tests.log`.
- No final evaluation has run. Do not inspect final move metrics before all choices freeze.
- After the running validation jobs finish, audit cache provenance, save validation reports, freeze via `research_final freeze`, then evaluate once via `research_final evaluate`.
- Old resume files from before the stricter identity fix intentionally cannot resume. Completed validation artifacts remain valid. Do not bypass identity validation.
- Final receipt `final-consumed.json` must never be deleted to tune against the same final games.
- Local commits: `f853d55` and `c1d5470`. Branch: `research/personalized-policy`. No remote push.

## December 16 continuation

- Recovered the interrupted request from the preceding chat and attached specification.
- Larger-model tuning and M4rpheus neural data scaling completed before the interruption. No final evaluation receipt exists.
- Independent production review passed the Go race suite, vet, formatting, generated openings, frontend typecheck/lint/91 unit tests/build, 28 standard browser tests, four real Maia browser tests, and 62 assistant tests plus the fake evaluator.
- Full ML suite: 222 passed using the pinned checkpoint and isolated test databases. Initial connection to a nonexistent database caused 35 setup errors, corrected before the successful run.
- Found a validation provenance gap: older reports did not bind metrics to exact checkpoints. `research_audit` now recomputes validation evidence from saved weights and verified snapshots, records inference artifact hashes, and never reads final labels.
- Strict freeze review requires matching dataset/configuration identities and artifact hashes, and freezes ResNet reference weights before final evaluation.
- Context cache identities now include prediction-time context fields. Regression tests failed before the fixes and passed afterward.
- Provenance audit completed: all 56 saved reports reproduced exactly (maximum selected-NLL difference zero). A second pass updates the context hash introduced during the audit.
- Full ML verification after the new guards: 233 passed, with 23 existing ONNX export warnings. No remaining test failures.
- Evaluation pipeline committed locally as `86eda64`.
- All 31 full-history hybrids completed. Independent strict verification passed all 87 candidate reports.
- Architecture, candidate artifacts, protocol, source, and five ResNet references are frozen in `services/ml/runs/personalization/study-v2/frozen.json`. Do not change policy source or study artifacts.
- Plot generation requires the optional runtime: `uv run --directory services/ml --with matplotlib python -m skewer_ml.research_report`. The initial plain command failed because matplotlib was absent. The corrected command passed.
- Loader preflight passed every selected Maia variant and frozen ResNet reference on validation positions.
- Final evaluation started at `2026-12-15T19:07:20Z`. Receipt `final-consumed.json` pins frozen SHA-256 `e7ec255d4afd7079d3a58169d25a90938982cdc062474a45c799b983f4c53d3a`. Never delete the receipt or rerun for model selection.
- Final evaluation completed successfully once. Report: `services/ml/results/personalization-final.json`. Log: `services/ml/runs/personalization/final.log`.
- Final move match: M4rpheus 61.84%, EricRosen blitz 65.32%, Fins 67.12%, Naroditsky 57.90%, EricRosen rapid 67.01%. Paired gains over calibrated generic 5M are 6.53, 5.58, 8.20, 16.38, and 5.99 percentage points. All five paired 95% intervals exclude zero.
- These gains combine foundation size and historical mixing. Three winners retain generic 79M weights plus history. Tuning, novel-position prediction, calibration, and sampled quality do not improve uniformly. See the final research report for ablations and limitations.
- Independent final audit verified all five cohorts, the protocol/source/receipt hashes, all 87 candidate artifacts, three foundations, and five ResNet references. Nothing changed after freeze.
- Final figures were rendered and visually inspected. Display spacing was adjusted to keep legends clear of data. No measurements changed.
- Published implementation and results to `main` at `547a8ed`. [GitHub CI](https://github.com/kwyj1bo/skewer/actions/runs/49625035689) verifies that revision. This documentation update records the publication handoff. Resume only to verify remote publication and CI if interrupted. Never delete `final-consumed.json`, change frozen candidates, or rerun evaluation to choose new models.
