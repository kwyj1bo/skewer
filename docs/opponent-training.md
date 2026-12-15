# Opponent training and the practice coach

This document describes legacy ResNet training and guided practice. Current human simulation defaults to learned-policy sampling without engine corrections or opening overrides. See [Maia-3 integration](maia3.md) and [current benchmark results](maia3-results.md).


Skewer supports preparation before an offline match. A personal model predicts an opponent's historical move choices. It cannot reproduce a person exactly.

## From username to practice

1. Select Chess.com or Lichess, enter a username, and select a time control.
2. Skewer builds a quick report from the requested recent games.
3. A background job imports the full public archive of finished standard games for that time control.
4. The ML worker fine-tunes a pretrained chess network on eligible moves by that player.
5. A background calibration job compares the served model with held-out real choices and fits the player’s move quality.
6. The default matched practice mode unlocks after calibration completes. Limited evidence is labeled.

Import counts appear beside the board. A recent report and a full training archive have different coverage. The interface shows both.

The user can explicitly select a general or partial model while waiting. A failed personal model pauses play instead of substituting a general network. Historical book preferences come from the report's game manifest.

## Why use a neural network?

The existing PyTorch network learns which move a human chooses from a legal position. Its board encoder supplies piece locations, castling rights, and the en passant square. A policy head predicts moves. A value head predicts results.

Personal training starts with a rating-band network, freezes its early layers, and adjusts later layers using the opponent's own moves. It does not train a chess engine from scratch for each username.

Full-history training has no position-count cap. A server cursor streams database rows into compact arrays. Training and evaluation process batches. Dataset memory still grows with position count. Large accounts need more memory and time.

Only eligible moves enter the dataset. The current encoder excludes underpromotions. Moves with a known clock below 20 seconds are excluded. Unsupported variants and custom starting positions are excluded during ingestion. Public archives cannot supply deleted or private games.

## Measure imitation without leaking games

The split assigns whole games to training, validation, and an independent test partition. About five-sevenths train the model. One-seventh selects the model and temperature. One-seventh reports independent test results.

All eligible games enter this process. Held-out moves are intentionally excluded from fitting. Training on test games would make the displayed accuracy misleading.

Skewer keeps the personal model only when validation likelihood improves over the base model. Metrics include:

- Imported games and completed archive coverage.
- Available and loaded positions, training scope, and any dataset limit.
- Training, validation, and test game counts.
- Base and selected model move-match rates and negative log likelihood.
- Independent metrics for the exported ONNX model, export validation, and training duration.

Top-one move match means the model ranked the historical move first. It does not measure Elo, playing strength, or the probability of predicting the next real encounter.

## How a practice reply is chosen

**Learned style + tactical checks** remains an optional stricter mode. The default is now **Match opponent**, described below. The personal network predicts preferred moves outside the report's historical book. Stockfish checks those preferences before the bot plays.

1. A rules check takes an available mate in one.
2. An unrestricted Stockfish search finds three reference continuations.
3. A separate search checks up to eight preferred moves from the book or personal network.
4. The selector samples the learned preferences that remain within 100 centipawns of the best verified continuation.
5. It rejects an immediate draw when a verified winning continuation exists. This includes stalemate and repetition.
6. When no preferred move passes, the bot selects a verified reference move and labels it **Stockfish correction**.

When search finds a forced mate, the selector keeps the shortest verified mate instead of prolonging it for style. The interface labels learned choices with tactical checks, engine corrections, and rules checks. If verification fails, play pauses with a retry button. It does not play an unchecked move.

Select **Quick**, **Balanced**, or **Thorough** for 1.2, 2.4, or 4 seconds of total search time per reply. The unrestricted search uses 40 percent. Candidate verification uses 60 percent. Engine queueing, model inference, and network overhead can add time. A cached result or mate in one can return immediately. These budgets perform calculation rather than adding an artificial delay.

**Raw imitation** remains an experimental option. It samples the book or neural predictions without tactical search and can blunder or stalemate. Neither mode establishes the player's Elo. Checked practice is a guided rehearsal: engine corrections change the raw model's move distribution. The reported move-match metrics measure the raw exported network, not the checked bot's playing strength.

The analysis API accepts at most eight legal UCI `searchMoves`. Restricted searches use separate cache entries and cannot overwrite universal position evaluations. Board navigation preserves game history for repetition detection. Use **Export game PGN** to inspect or share the current practice line.

## Automatic calibration for any opponent

Calibration runs after every new model, for either platform and each time control. Existing models start calibration when their practice page opens. The job uses the exported ONNX bytes that the browser actually loads. It does not contain a special rule for any username.

The neural network predicts style. Calibration adjusts how strongly engine quality influences those preferences. It fits a global weight and separate opening, middlegame, and endgame weights when each phase has enough validation evidence. It never inserts random mistakes to satisfy an aggregate error rate.

The job selects up to 128 validation positions and 128 independent test positions. They come from separate games using the same partitions as model training. It balances color and phase, with at most one position per game and phase. Games stored after the model snapshot cannot enter. Known clocks below 20 seconds are excluded. Unknown clocks remain eligible, as in training.

Stockfish evaluates the real historical move and the bot’s alternatives from each sampled position. Historical moves outside the candidate pool are evaluated separately and cannot change the bot’s pool. The fitted weight makes the bot’s expected evaluation loss approach the player’s observed loss. Only validation games choose the weights. Test games measure the remaining gap and expected exact move match.

The independent report shows sample sizes, opponent and bot losses, their gap, and a 95 percent confidence interval from whole-game bootstrap samples. A broad interval or a remaining quality gap produces **limited fit**. Fewer than 24 positions or 12 games in either partition produces **insufficient data**. No completed measurement means no claim of calibration. A limited profile remains playable with its warning. Tactical checks and raw imitation require explicit selection while calibration is unavailable.

Matched practice uses the same candidate rules and fixed search work as calibration: 60,000 nodes for three reference lines, then 180,000 nodes for up to eight neural preferences. Each search starts with a clean engine state, one thread, and 16 MiB of hash. Node limits specify actual work rather than a decorative wait. Interrupted searches fail instead of becoming calibration evidence. Search results and profiles include the engine version. A different engine requires recalibration.

The bot retains automatic mates and avoids an immediate draw when it has a verified winning continuation. A game pins its model and calibration, so background training cannot switch opponents midway. These safeguards deliberately differ from raw historical imitation.

This measures move quality in sampled historical positions. It does not certify an online rating, an offline rating, equal match strength, or exact future decisions. Stockfish’s own strength controls use a separate rating scale, so copying an account’s displayed rating into that setting would not establish a match. See the [official Stockfish explanation of strength limits](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html). Personalized move prediction follows the transfer-learning approach described in [Learning Models of Individual Behavior in Chess](https://www.cs.toronto.edu/~ashton/pubs/maia-individual-kdd2022.pdf).

Request an existing model’s calibration without importing or retraining:

```http
POST /api/players/{id}/bot/calibrate?timeClass=blitz
```

The durable `ml.calibrate` job stores its result under that model’s metrics. Queue deduplication and model checks make retries safe. Both the API and ML worker need the same Stockfish build. Their Docker images use Debian Bookworm packages for this reason.

## Import and model isolation

Models and jobs are scoped by player and time control. Legacy models with unknown scope remain stored but are not served as scoped models.

Chess.com imports checkpoint completed monthly archives. Lichess imports checkpoint stream timestamps. The job yields between bounded slices and resumes from its persisted cursor. Repeated games are deduplicated. Database failures stop the job instead of claiming a complete archive.

The API exposes import coverage from `GET /api/players/{id}/bot?timeClass=rapid`. Request a full import and training with:

```http
POST /api/players/{id}/bot?timeClass=rapid&fullHistory=true
```

Provider evaluations can support scouting. Neural imitation learns real moves and does not require Stockfish to evaluate every historical position first. Deep engine analysis remains a separate task.

## AI explanations

Open the practice coach beside the board and select **Connect AI**. Add an Anthropic API key and select a supported model or the configured server default.

The browser keeps the key in React memory for that tab. Reloading clears it. It does not save the key to local storage, session storage, conversation history, or application logs. Each question sends it to Skewer in the `x-assistant-api-key` header. Skewer creates a separate provider client for that request and closes it afterwards.

Use HTTPS when hosting the application. The provider can charge for requests. The server receives the key to call the provider. This is not an encrypted credential vault.

For a question about the last move, the browser sends the previous position, the played move, and the resulting position. The server verifies that the move connects those positions. The assistant compares Stockfish evaluations before and after and reads exact board facts. It also has tools for legal continuations, repertoire evidence, and report statistics.

The assistant uses the stable [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create). It does not need a separately fine-tuned language model to explain moves. The chess network predicts moves. Stockfish calculates lines. The language model explains the evidence.

Without a configured server key or a user key, the local service uses deterministic demo responses. The interface labels this mode. A live provider response requires a valid key and provider access.

## Live verification on December 13, 2026

The local run used an Apple M5 with 24 GiB RAM and four PyTorch CPU threads. It imported M4rpheus's complete available Chess.com blitz archive into a separate verification database.

| Measurement | Observed result |
|---|---:|
| Imported public games | 2,658 |
| Games with eligible encoded moves | 2,654 |
| Eligible encoded moves | 70,807 |
| Training / validation / test games | 1,903 / 372 / 379 |
| Training / validation / test positions | 50,744 / 9,937 / 10,126 |
| Import job duration | 28.0 seconds |
| ML job duration | 139.0 seconds |
| Base FP32 independent top-one match | 44.46% |
| Fine-tuned FP32 independent top-one match | 47.04% |
| Exported INT8 independent top-one match | 46.83% |
| Exported INT8 independent top-three match | 71.29% |
| Exported model size | 737,919 bytes |

The exported model test evaluated all 10,126 independent positions with legal-move masking. Quantization changed predictions, so the interface distinguishes exported and pre-export measurements.

A browser smoke test loaded that ONNX model and received a legal learned reply after 1.a3. The demo coach compared the last move through the real Stockfish API. A live Anthropic answer was not tested because no user key was available.

## Practice quality regression checks

A user reported an avoidable stalemate with two queens against a lone king. A browser regression reproduced that behavior before the fix. The default practice mode now checks historical book moves as well as neural predictions.

A local smoke test used the real M4rpheus INT8 model and the same TypeScript selector as the website. White sampled the raw model. Black used either the raw model or checked practice, with a 1.2-second search budget. No historical book was used in these runs.

| Starting position and random seed | Raw control | Checked practice |
|---|---|---|
| Initial position, seed 17 | Stalemate at 138 plies | Black checkmated at 66 plies |
| Initial position, seed 42 | Unfinished at the 200-ply limit | Black checkmated at 60 plies |
| Queen and king against a lone king, seed 17 | Not measured | White checkmated in 9 plies |

The endgame started at `8/8/6K1/8/3Q4/8/8/7k w - - 0 1`. The raw control is network self-play. These small checks test legal play and conversion. They do not measure Elo or fidelity to the real player. Search timing varies with cache state and other local work. A separate browser smoke test verified the real model, the 2.4-second budget, candidate-restricted searches, and a labeled learned reply without page errors.

Automated regressions also cover forced mates, Black's evaluation perspective, repetition, engine failure and retry, cancellation, PGN export, root-move validation, and cache isolation.

## Measured local calibration

On December 13, 2026, the real exported M4rpheus Chess.com blitz model completed the automatic job using Stockfish 19. The job fit 128 validation positions from 114 games and tested 128 separate positions from 117 games. Both partitions contained 64 White and 64 Black positions.

| Independent measurement | Result |
|---|---:|
| Opponent mean loss | 74.53 cp per move |
| Bot expected mean loss | 59.00 cp per move |
| Bot minus opponent gap | -15.53 cp |
| 95% interval for the gap | -45.66 to 10.48 cp |
| Expected exact historical move match | 43.84% |

The predefined quality check accepted this profile. The point estimate still shows more precise bot play. The interval and sample size remain visible. This is not an Elo-equivalence result.

The fitted global weight was 0.40183. Opening, middlegame, and endgame weights were 0.52613, 0.34721, and 0.51427. These values came from validation games. The test set did not select them.

Eight direct Go API versus Python evaluator checks matched root moves, centipawn scores, and mate scores. They covered both colors, restricted candidates, and an endgame. Shared probability fixtures passed in Python and TypeScript. Two complete calibrated-versus-raw-network games ended in mate at 14 and 62 plies. A queen endgame converted in nine plies. These are smoke tests, not rating estimates.

Backend race tests and vet, 98 ML tests with PostgreSQL and live Stockfish, 71 frontend unit tests, TypeScript, ESLint, production build, and 28 desktop/mobile browser checks passed. Two existing PyTorch exporter deprecation warnings remain. A Docker image build was not run.
