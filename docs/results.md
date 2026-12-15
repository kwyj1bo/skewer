# Results

These are historical ResNet and analysis results. The current Maia-3 comparison uses fresh chronological holdouts and reports its own limitations in [maia3-results.md](maia3-results.md). Historical Stockfish-assisted practice numbers do not describe pure human simulation.


Every number on this page comes from a command in this repo. The command is given above each table. Numbers marked *synthetic* come from hand-written test sets, not from real users.

All runs: Apple M-series laptop (10 cores, 24 GB), PyTorch MPS for training, CPU for inference. The raw outputs are in `services/ml/results/` and `assistant/eval/`.

## 1. Human-move networks (one per rating band)

Data: the Lichess standard games dump for November 2026, streamed through `skewer_ml.etl`. A game goes into a band when both players are inside it (1100–1399, 1500–1799, 1900–2199). Blitz and rapid only. Moves made with less than 30 seconds on the clock are dropped. 4,000,000 positions per band; the validation and test splits are whole games (hash of the game id), so no game is in two splits.

Model: ResNet, 6 blocks × 64 channels with squeeze-excitation, 585k parameters. Policy head over 4096 from-to moves (board mirrored to the side to move) and a win/draw/loss head.

```
cd services/ml
curl -s https://database.lichess.org/standard/lichess_db_standard_rated_2026-11.pgn.zst \
  | zstd -dc | uv run python -m skewer_ml.etl --out data/bands --per-band 4000000
uv run python -m skewer_ml.train --band 1100   # and 1500, 1900
uv run python -m skewer_ml.evaluate            # writes runs/eval.json (copy: services/ml/results/eval.json)
```

### Move matching on the test split (top-1 accuracy, 20,000 positions per band)

| Test band | Model 1100 | Model 1500 | Model 1900 | Stockfish d10 | Random legal |
|---|---|---|---|---|---|
| 1100 | **41.7%** | 41.1% | 38.8% | 34.1% | 6.5% |
| 1500 | 40.9% | **41.3%** | 40.5% | 36.2% | 5.9% |
| 1900 | 38.3% | 40.2% | **41.3%** | 38.4% | 5.4% |

Each band's own model is the best predictor of moves in that band (the diagonal). Stockfish's best move matches fewer human moves, and its gap grows as the rating goes down. This is the reason Skewer uses these networks for the "what would a human here play" view instead of the engine.

Stockfish was checked on 2,000 positions per band (depth 10), the networks on 20,000.

### Value head (who wins from here)

| Test band | Log loss (own model) | Baseline (band's result frequencies) | Calibration error (ECE) |
|---|---|---|---|
| 1100 | 0.771 | 0.863 | 0.017 |
| 1500 | 0.802 | 0.888 | 0.012 |
| 1900 | 0.851 | 0.929 | 0.009 |

### Validation during training (`services/ml/runs/base-*/metrics.json`)

| Band | Top-1 | Top-3 | Policy NLL | Steps |
|---|---|---|---|---|
| 1100 | 41.5% | 67.6% | 2.025 | 7,500 |
| 1500 | 41.3% | 67.2% | 2.030 | 7,500 |
| 1900 | 41.1% | 67.7% | 2.017 | 7,500 |

## 2. Small and fast: int8 ONNX for the browser

```
uv run python -m skewer_ml.export --run runs/base-1500 --name base-1500 --data "data/bands/1500/*.parquet"
```

Static int8 quantisation (onnxruntime, QDQ, per-channel weights, calibrated on 2,048 training positions), checked on 4,000 validation positions. The registry is `services/ml/models/registry.json`.

| Model | fp32 size | int8 size | fp32 move match | int8 move match | Same top move | fp32 ms | int8 ms |
|---|---|---|---|---|---|---|---|
| base-1100 | 2.37 MB | 0.74 MB | 41.2% | 40.8% | 93.1% | 0.32 | 0.19 |
| base-1500 | 2.37 MB | 0.74 MB | 39.9% | 40.1% | 92.1% | 0.34 | 0.19 |
| base-1900 | 2.37 MB | 0.74 MB | 41.6% | 41.6% | 92.0% | 0.34 | 0.19 |

Latency is one position, batch 1, CPU, onnxruntime in Python. int8 is 3.2× smaller and loses at most 0.4 points of move match. The browser runs the same files with onnxruntime-web. The TypeScript encoder is checked against a Python fixture (`apps/web/lib/__tests__`), so the browser and Python give the same numbers.

## 3. Playing strength (no search)

```
uv run python -m skewer_ml.strength --model runs/base-1500/model.pt --out runs/strength-1500.json
```

The network samples a move from its top 8 at temperature 1 and does no search. It plays 40 games against Stockfish at each `UCI_Elo` level (50 ms a move), alternating colours. The rating is the maximum-likelihood fit of the scores.

| Model | vs 1350 | vs 1600 | vs 1850 | Estimate (Stockfish UCI_Elo scale) |
|---|---|---|---|---|
| base-1100 | 10.0% | 0.0% | 0.0% | ~915 |
| base-1500 | 8.8% | 2.5% | 1.3% | ~960 |
| base-1900 | 5.0% | 6.3% | 1.3% | ~960 |

All three land at about 900–1000: without search the bands hardly differ in strength, even though they differ in which moves they play (section 1). The estimates are below Stockfish's lowest level (1320), so they are extrapolations with wide error bars. A pure policy network with no search plays below the band it imitates: it copies the band's moves, including its mistakes, and never calculates. This is the expected result for a "human-like" bot (Maia reports the same), and it is the reason the opponent bot is used to practise openings and typical positions, not as a strength test.

## 4. Opponent bot (fine-tuned on one player)

```
# scout the player first (300 games), then:
curl -X POST 'localhost:8088/api/players/<id>/bot?timeClass=blitz'
curl 'localhost:8088/api/players/<id>/bot?timeClass=blitz'   # metrics
```

The base model for the player's rating band is copied, the stem and first 3 blocks are frozen, and the rest is fine-tuned on the player's own moves. One game in seven is held out. Training stops early on the held-out games. The tuned model is kept only if its held-out NLL beats the base model. Then a temperature is fitted on the held-out moves.

| Player (real, public) | Games | Train / held-out moves | Base model | Held-out top-1 base → tuned | NLL base → tuned | Temperature | Train time |
|---|---|---|---|---|---|---|---|
| hikaru, Chess.com blitz | 300 | 10,936 / 2,165 | base-1900 | 33.1% → 33.7% | 2.262 → 2.239 | 1.2 | 52 s |
| M4rpheus, Chess.com blitz | 1,996 | 45,864 / 7,328 | base-1500 | 43.9% → 47.1% | 1.977 → 1.827 | 1.1 | 126 s |
| EricRosen, Lichess blitz (trained by default after a scout) | 1,975 | 68,357 moves | base-1900 | 37.1% → 41.7% | | | 253 s |

Every finished scout starts this by default (unless the player got a bot in the last 7 days), and so does opening the practice board for a player with no bot. The practice board shows the time left, estimated from the timings below. Training first downloads up to 2,000 of the player's games in that time class (`bot.fetch`, about 40 s for 2,000 Chess.com games; no engine analysis is needed because only their moves are used), then queues `ml.bot`. Top-3 for M4rpheus went from 67.1% to 70.7%.

**Playing strength.** The network does no search, so sampling from it alone blunders far more often than the player. In play, the browser checks the bot's likely moves (up to 6) with Stockfish and plays a mistake (a move that loses 20%+ winning chances) only with the player's own measured error rate for that phase, from their scout (M4rpheus blitz: 6.8% of opening moves, 19.7% middlegame, 11.1% endgame). Otherwise it plays one of their likely sound moves, chosen by the bot's probabilities (`apps/web/lib/bot/guard.ts`).

The gain is small for hikaru. Hikaru is rated about 3,400, far above the highest band, so 300 games move a 1900-band network only a little. Players inside a band are the intended use. These style numbers are measured on one player only; treat them as a demonstration, not a benchmark.

## 5. Mistake patterns (tactical themes)

```
uv run python -m skewer_ml.puzzles etl         # 600,000 Lichess puzzles
uv run python -m skewer_ml.puzzles train       # runs/themes/metrics.json (copy: services/ml/results/themes-v1.json)
```

A multi-label classifier for 26 Lichess puzzle themes on top of the 1500-band trunk, with a 64-dimension embedding layer. 570,202 training puzzles, 20,000 held out (by a hash of the puzzle id).

| Metric (20,000 held-out puzzles) | Value |
|---|---|
| Mean average precision, 26 themes | 0.486 (mean theme prevalence 0.073) |
| Precision@10 in embedding space (neighbour shares a theme) | 59.4% (random: 25.2%) |
| Best themes (AP) | mate 0.92, back-rank mate 0.87, mate in 1 0.81, kingside attack 0.81 |
| Weakest themes (AP) | interference 0.04, clearance 0.13, removing the defender 0.16 |

**Per-theme thresholds.** Training used `pos_weight` (rare themes weighted up to 20x), which raises every probability. A fixed 0.5 threshold then marked 16.9% of (puzzle, theme) pairs, but only 7.3% are true labels. `uv run python -m skewer_ml.puzzles calibrate` picks, for each theme, the threshold with the best F1 on the held-out puzzles and stores it in the checkpoint. The calibrated thresholds (0.48–0.92) mark 8.3% of pairs, with macro F1 0.49 (`services/ml/results/themes-calibration.json`). On a 539-mistake scout (hikaru, Chess.com blitz), "missed a fork" fell from 50% of mistakes at 0.5 to 29% with calibration.

**Groups of similar mistakes.** HDBSCAN came first. On the real mistakes it put about 70% of the points into one group and called the rest noise, so it named nothing useful. The report now uses KMeans on the unit embeddings, with k from 3 to 8 picked by cosine silhouette (seeded). The silhouette is low (0.24 on the scout above), so the report shows it and calls the groups tendencies. The three groups found: middlegame forks and discovered attacks; endgame mating patterns; middlegame exposed-king positions.

Known limit: the model learned on puzzles, and real mistake positions are not puzzles. On real games it flags some themes more often than puzzles contain them (trapped pieces in 12% of the scout's mistakes after calibration, against 1.4% of puzzles). So the report compares a player's theme rates with other scouted players' rates from the same model, never with puzzle rates.

## 6. Opening retrieval (RAG)

```
cd services/assistant
uv run python -m skewer_assistant.rag_eval      # output: services/assistant/eval/rag-results.txt
```

Corpus: 4,310 passages (3,865 from lichess-org/chess-openings, 445 from Wikibooks Chess Opening Theory). Golden set: 30 hand-written queries (*synthetic*). 20 name an opening, 10 give only a position (moves or FEN).

| Ranker | Recall@5 (all) | MRR (all) | Recall@5 (named) | Recall@5 (position only) |
|---|---|---|---|---|
| BM25 | 0.50 | 0.337 | 0.70 | 0.10 |
| Dense (LSA) | 0.63 | 0.533 | 0.90 | 0.10 |
| BM25 + dense | 0.67 | 0.532 | 0.85 | 0.30 |
| Position match only | 0.33 | 0.333 | 0.00 | 1.00 |
| Hybrid, plain RRF | 0.73 | 0.673 | 0.85 | 0.50 |
| **Hybrid, position weight 2** | **0.90** | **0.832** | 0.85 | **1.00** |

Text retrievers cannot find an opening from a position (0.10). An exact match on the position (EPD) finds every one, and transpositions too. Giving the position list double weight in reciprocal rank fusion gives the best overall result.

## 7. Assistant golden set

```
cd services/assistant
uv run python -m skewer_assistant.evaluate --out eval/results-fake.json
```

25 hand-written questions (*synthetic*) across off-topic, injection, engine, human-move, opponent, opening and stats questions. There is no LLM key on the build machine, so this run uses the deterministic fake model. **These numbers test the plumbing (router, tool calls, move validator), not the quality of a language model.**

| Metric (fake model) | Value |
|---|---|
| Route accuracy | 1.00 |
| Tool recall | 1.00 |
| Required facts in answer | 1.00 |
| Moves in answers that are legal | 1.00 |

With `ANTHROPIC_API_KEY` set, the same command runs against Claude and also reports tokens and latency.

## Scout throughput and the deep check (v3)

Apple M5 (10 cores, 24 GB), Stockfish 19, `BATCH_ENGINES=6`, `ANALYSIS_DEPTH=12`, `DEEP_DEPTH=18`, 32 MB hash per engine. Measured with a script that creates a scout and polls `GET /api/scouts/{id}` every 2 s.

| Scout | Positions | Searched | Report ready | Deep check done |
|---|---|---|---|---|
| Chess.com danielnaroditsky, blitz, 100 games | 9,033 | 8,676 | 69.4 s | 89.8 s (21.2 s of search, 40 mistakes, 29 puzzles) |
| Lichess Fins, blitz, 100 games | 6,597 | 18 (the rest had Lichess evaluations or were cached) | 22.2 s | 45.0 s |

Deep check over the five reports that existed before it (hikaru 300, M4rpheus 100, EricRosen 50, DrNykterstein 50, kwyj1bo 6 games): 174 mistakes searched again, 169 confirmed, 5 refuted (2.9%), 98 puzzles, 17–55 s per report. Running it again made no engine searches (all from `position_lines`).
