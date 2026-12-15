# Personalization methodology audit

Audit date: December 15, 2026.

This audit reads the existing data, training, benchmark, export, and browser policy code. It does not establish new model performance.

## Verified baseline

The existing comparison uses complete games and chronological partitions. It removes identical complete move sequences before splitting. Timestamp ties remain together.

`human_data.positions` replays both players' moves and retains only the target player's labels. It preserves seven previous moves for eight-board input. Malformed games contribute no partial rows.

`MaiaPolicy` loads the checkpoint strictly. It uses upstream history tokenization, rating inputs, legal move indices, and promotion vocabulary. The existing export compares native and ONNX legal logits.

`train_personal` selects weights on validation NLL. It starts with the generic weights as a candidate. `fit_temperature` also uses validation data.

The browser's `humanReply` samples the complete legal policy. The Maia branch in `play-board.tsx` returns before the guided-practice branch. Stockfish analysis and book requests do not change that branch's move.

The reported gains are modest. They do not establish population-wide personalization or complete behavioral fidelity. The existing documentation correctly retains negative results.

## Findings

### Existing test sets are development data

The 100-game comparison, strategy comparisons, and 500-game sweep have already informed development. Their test sets must become development benchmarks.

A different seed or subset from these snapshots does not create an untouched final test. The 500-game snapshot contains the smaller M4rpheus snapshot.

The existing code evaluates test data for every experiment. `maia_experiment.personalize` evaluates the base before training and selected models afterward. `maia_sweep` evaluates each configuration on the same test games.

These calls do not directly feed gradients. However, repeated inspection lets humans select methods using test results. A sealed final evaluation needs a separate command and manifest.

### Acceptance does not establish a meaningful gain

`train_personal` accepts any validation NLL gain above 0.0001. This threshold prevents numerical ties but does not measure uncertainty.

Epoch selection and temperature fitting reuse one small validation partition. This is valid development practice, but the acceptance result can be unstable.

Use chronological development folds to choose a fixed configuration. Compare it against a calibrated generic model. Require a prespecified practical improvement before enabling a new component.

Do not describe a small validation gain as statistically established. Retain the generic model when evidence remains weak.

### Confidence intervals do not compare models directly

`human_benchmark.bootstrap_games` produces separate confidence intervals for each model. It does not calculate a paired interval for their difference.

Use the same resampled game indices for every policy. Report paired changes in NLL and top-1 accuracy. Preserve game dependence within each sample.

Also report equal-player averages. A pooled move average otherwise gives longer games and active opponents more influence.

### Data provenance needs stronger hashes

The current manifest hashes local game IDs, timestamps, and full move sequences. It does not hash ratings, clocks, colors, results, or time controls.

Those fields affect labels, conditioning, or future experiments. Changing them can leave the manifest unchanged. Experiment caches can then reuse results for different inputs.

Add a versioned content hash of every consumed field. Store platform game identifiers and source URLs when available. Local database IDs alone cannot reproduce a dataset elsewhere.

Hash the complete serialized snapshot separately. Store extraction configuration, checkpoint hash, source revision, feature schema, and code revision with each experiment.

### Snapshot names do not fully identify datasets

`human_compare` reuses a snapshot based on player ID, time class, and requested game count. It does not verify a requested date window.

The output training folder also omits some configuration fields. Its metrics cache checks configuration and current manifests, which reduces accidental reuse.

Use immutable experiment directories keyed by a configuration digest. Refuse conflicting output paths. Record actual games returned separately from requested games.

### Time-control and rating effects need controls

The benchmark uses blitz games. Production Maia jobs default to `all` when no time class is supplied. The model has no explicit time-control input.

A pooled dataset can mix different behaviors. Use separate time-class cohorts until an explicit context model passes validation.

The fixed Chess.com rating shift is an approximation. Preserve original ratings and platform. Compare mapped and unmapped conditioning on development data.

The browser uses mean historical ratings from training. Benchmark rows use ratings recorded for each game. This creates a deployment mismatch when ratings change.

Include a replay benchmark with session-available rating conditioning. Do not assume per-game ratings and historical means produce equivalent probabilities.

### Clock values can leak future information

The database schema defines `game_moves.clock_cs` as the mover's clock after the move. `HumanPosition.clock_cs` currently copies that field.

The current Maia model does not consume it, so this does not affect current policy inference. A future context model must not use it directly.

Derive the mover's clock before the move from their previous move and increment rules. Mark unknown initial clocks explicitly. Exclude move duration unless practice supplies it before prediction.

### Repeated positions need separate interpretation

Complete-game separation permits legitimate repeated positions across partitions. That matches an opponent-preparation use case. It must remain distinct from unseen-position generalization.

The current familiar-position group covers openings only. Add repeated and novel groups across every game phase.

An empirical policy must use training games only. Tune smoothing and mixture weights on validation data. Never build it from the existing general opponent-book endpoint without verifying its source games.

Position keys should include board layout, side to move, castling rights, and legal en passant rights. Record whether repetition and history differ.

A board-only lookup can pool positions with different repetition contexts. Measure this limitation instead of claiming complete state identity.

### Current deployment parity evidence is narrow

Exports check up to 128 validation positions and exact top-1 agreement. Tests also cover black perspective, castling, en passant, and promotions.

Add probability-distribution error and NLL change after export or quantization. A preserved top move can hide changed sampling behavior.

The browser softmax uses float32 probabilities before temperature scaling. Test low-temperature and tiny-probability cases when changing sampling or mixtures.

Measure browser latency and memory separately from native CPU inference. Current process RSS is a cumulative high-water mark, not per-model memory.

## Available data coverage

The following counts come from read-only metadata queries. They precede replay validation and duplicate removal.

| Opponent | Stored relevant games | Coverage concern |
|---|---:|---|
| M4rpheus | 2,010 blitz | Existing 100/500 snapshots already inspected |
| EricRosen | 1,976 blitz, 713 bullet, 268 rapid | Blitz benchmark inspected; other classes remain separate tasks |
| hikaru | 329 blitz | 177 games after December 1, 2026; no policy results inspected in this audit |
| danielnaroditsky | 1,996 blitz | Latest stored game is October 2025 |
| Fins | 1,972 blitz | Latest stored game is November 2026 |
| DrNykterstein | 614 blitz | Existing inspected holdouts include possible pretraining overlap |
| Mykola-Bortnyk | 280 blitz | Latest stored game is October 2025 |
| nihalsarin | 122 blitz | Latest stored game is October 2025 |

The stored opponents mostly represent high-rated players. M4rpheus adds one lower-rated cohort. This does not provide broad rating coverage.

The local snapshot inventory contains four datasets: M4rpheus 100/500 blitz games, EricRosen 100 blitz games, and DrNykterstein 100 blitz games.

The documented Maia pretraining endpoint is July 2025. The documented ResNet endpoint is November 2026. Date separation depends on those provenance claims.

## Fresh final evaluation protocol

1. Mark every existing benchmark snapshot and reported test partition as development data.
2. Choose opponents using metadata before inspecting their move predictions.
3. Reserve complete final-test games in an immutable manifest.
4. Reject exact duplicate game sequences across all partitions.
5. Use training and validation dates strictly before the final-test window.
6. Keep final-test moves outside training snapshots and historical policy tables.
7. Freeze the feature schema, candidates, configuration, and selection rule.
8. Run the final evaluator once after that freeze.
9. Report every registered opponent, including failures and generic fallbacks.
10. Treat later method changes as a new study with new final data.

Use at least two evaluation tasks. Returning-player evaluation tests future games of known development opponents. New-player evaluation tests transfer of the selected method to uninspected opponents.

For returning players, fetch games after the latest inspected snapshot when available. An older uninspected game is not a chronological future holdout.

Hikaru is a possible new-player cohort from current storage. Reserve it before experiments. Do not develop on its final labels or use its results for selection.

A small set of elite players cannot support a representative claim. Add lower and middle rating cohorts through bounded, permitted public imports.

Prefer a fixed final window and prespecified minimum complete-game count. Declare insufficient data instead of changing the window after seeing scores.

## Controlled development experiments

Start with generic and personalized Small models on fixed development folds. Calibrate both policies so NLL improvements do not conflate calibration and adaptation.

Add a historical policy with a neural Dirichlet prior. Tune one smoothing parameter on validation data. Back off completely on unseen positions.

Compare generic plus history, personalized alone, and personalized plus history. Report repeated-opening and novel-middlegame changes separately.

Next compare available larger generic models on those same folds. Measure accuracy and cost before adding complex personalization layers.

For partial tuning and LoRA, use a small registered search budget. Match training examples and maximum update counts. Report all configurations and seeds.

A new player embedding requires a trained conditioning path. A frozen pretrained model cannot interpret an arbitrary new vector without training that path.

Use learning curves with fixed validation games. Development learning curves can share a development test. They must not expose sealed final data.

Add KL regularization toward the generic policy only as a registered ablation. Evaluate unfamiliar positions to check whether adaptation harms general behavior.

## Final reporting requirements

Report top-1, top-3, top-5, NLL, mean reciprocal rank, multiclass Brier score, and calibration. Report paired game-bootstrap differences.

Separate repetition, phase, color, rating, and time-class groups. Include group game counts and move counts. Avoid claims based on tiny groups.

For behavioral fidelity, compare repeated seeded samples with actual human move quality. Use independent Stockfish searches with identical settings.

One sampled move at 32 positions cannot establish a blunder distribution. End-to-end simulated games also require off-policy evaluation because positions diverge from recorded games.

Report checkpoint size, opponent artifact size, training time, isolated memory, and native/browser latency. Identify unsupported hardware and untested exports explicitly.

Keep licensing gates active. A successful experiment does not authorize model redistribution.
