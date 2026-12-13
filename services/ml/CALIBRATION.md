# Held-out engine quality calibration

The ML worker handles `ml.calibrate`. New `ml.bot` models enqueue calibration in the model insert transaction.
The job payload contains `playerId`, `modelId`, and `timeClass`.
The live-job dedupe key is `ml.calibrate:<modelId>:v1`, shared with the API endpoint for existing models.
The worker writes only `bot_models.metrics.calibration` for that exact model, player, time class, and SHA-256.

Run the handler directly from `services/ml`:

```sh
DATABASE_URL=postgres://skewer:skewer@localhost:5432/skewer \
STOCKFISH_PATH=/opt/homebrew/bin/stockfish \
uv run python -m skewer_ml.calibrate --player-id 1 --model-id 1 --time-class blitz
```

The CLI uses the same handler and propagates failures with a nonzero exit code.
It does not claim or complete an existing queue job.
The queue worker can complete that job later without repeating a compatible finished calibration.
A session advisory lock prevents concurrent calibration of one model.
Engine failures propagate to the job runner for retries. They never produce `ready` metrics.

## Data and fitting

Validation uses `crc32(game_id.to_bytes(8, 'little')) % 7 == 0`.
Independent testing uses bucket 1. Buckets 2 through 6 never enter calibration.
Neither global nor phase penalties use test outcomes.
Samples include only the requested player's legal standard-game moves in the model's time class.
The `all` scope includes all time classes. Legacy models without an explicit scope are rejected.
Known clocks below 20 seconds are excluded. Unknown clocks remain eligible, matching NN training.
Both game storage time and game play time must precede the model timestamp.
Selected games are replayed from SAN to recover history and counters. Invalid replays are excluded.

Each partition has at most 128 positions, balanced across available color and phase strata.
Sampling uses deterministic SHA-256 ranks and at most one position per game and phase.
Each partition needs 24 positions from 12 games. Otherwise, status is `insufficient` and no engine starts.
A phase penalty needs 24 validation positions from eight games. Other phases use the global penalty.
Phase rules match `apps/web/lib/bot/guard.ts`.

The deployed ONNX bytes supply legal probabilities. The stored personal temperature controls sampling.
The policy starts with unrestricted Stockfish top three and network top eight.
When the root is winning by more than 100 cp, immediate draws are removed before selecting network top eight.
The restricted search evaluates those preferred moves only. Restricted scores override duplicate root scores unless either search verified a winning mate.
In that case, the shortest verified winning mate score remains valid.
The final pool is the deduplicated union of root and restricted lines, in that order.
The historical move is evaluated separately when absent. It never expands the bot pool.
Engine alternatives outside the model vocabulary use probability `1e-12`, including underpromotions.
Mate-in-one choices bypass penalties. A verified winning mate keeps only the shortest verified continuations.
Draw rules use full replay history, including current threefold repetition and the fifty-move rule.

Mover scores are clamped to [-1000, 1000] cp before subtraction.
Forced mates map directly to +1000 or -1000 cp. Mate distance affects selection, never centipawn loss. Loss is clamped to [0, 1000] cp.
The reference is the best evaluated root or candidate score. Historical scores do not change that reference.
Weights are `exp(log(max(p, 1e-12))/temperature - penalty*lossCp/100)`, normalized with a stable softmax.
Global fitting matches the expected validation mean to the observed human mean within the supported weight range.
A bounded bisection fit uses the monotone expected loss over penalties from 0 to 64. It runs 25 iterations. Unreachable targets use the closest boundary. Flat distributions use zero. This avoids gaps from a coarse settings grid.

## Engine parity and reporting

The API engine and ML engine must use the same Stockfish build.
Both Docker runtime images use Bookworm and its Stockfish package. Rebuild both images together.
Set `STOCKFISH_PATH` when the engine is outside `PATH`.
Calibration records the engine name, one thread, 16 MB hash, 60,000 root nodes, and 180,000 candidate nodes.
Each search starts a fresh UCI game, which resets hash state.
The worker reads incremental UCI info and rejects lower and upper bounds.
It keeps the latest exact line per MultiPV slot, then collects unique moves in the API engine order.
Natural node completion can leave duplicate slots from different depths. Only returned unique exact moves enter the pool.
Engine searches use a fresh normalized FEN with counters `0 1` and no history, matching the API's UCI path.
Draw and phase rules retain the original replayed board.
Searches send a node limit only. A three-second wall watchdog raises on stalled searches.
Natural completion before the node limit is valid, including proven mates. Timed-out searches are never cached.
Each run keeps at most 256 cached engine searches.

`test.gapCp` is expected bot mean loss minus human mean loss.
`test.meanLossCi95` is the 95% CI for that gap, not for human loss or bot loss alone.
It uses 2,000 deterministic bootstrap resamples of whole games and position-weighted means.
`test.botMeanLossCi95` reports a separate bot-loss CI.
`test.moveMatch` is the mean probability of the historical move under the final bot distribution.
A historical move outside the pool has match probability zero.

Status is `ready` only when `abs(gapCp) <= max(15, gap CI half-width)` and the half-width is at most 50 cp.
The 50 cp bound is a predefined practical uncertainty threshold. Larger uncertainty produces `limited` with a reason.
A quality gap outside tolerance also produces `limited`, with the discrepancy preserved.
These metrics describe quality matching. They do not measure Elo or exact playing strength.
Per-sample progress records `partition`, `completed`, and `total`. Final metrics include sample digests and stratum counts.

The shared probability fixture is `tests/fixtures/quality-v1.json`.
Python's public `skewer_ml.calibration_quality.quality_probabilities` and the browser implementation must pass these cases.
