# Personalized human policy research progress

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
9. Make local incremental commits. Do not push this request without new explicit authorization.

## Experimental rules

- Human moves provide policy supervision. Outcomes never enter policy context.
- Complete, deduplicated games and chronological boundaries. Keep timestamp ties together.
- Scaling comparisons share holdouts. Record seeds, hashes, costs, failures, and skipped experiments.
- Use paired game bootstrap for deltas. Absolute model intervals do not prove a significant difference.
- Bounded local jobs only. No paid infrastructure or large corpus downloads.

## Current work

- Existing database contains more histories than the previous benchmark, including rapid games.
- Official 23M and 79M checkpoints are about 92 MB and 316 MB. Research agent verified hashes and revisions.
- Existing measured data cover three blitz players. Broader rating coverage is still limited.
- Next: reserve fresh datasets and build configurable foundation loading.

## Resume

Read this file, `docs/personalization-audit.md`, and `docs/personalization-upstream.md`.
Check `git status --short` before edits. Untracked datasets and weights belong under `services/ml/runs/personalization`.
Never rerun consumed final games to choose a new model. Record a new study instead.
