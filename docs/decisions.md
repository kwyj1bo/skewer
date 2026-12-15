# Decisions

The main design choices, the options that were rejected, and why.

## System

**One Postgres database, no broker.** The queue is a table read with `SKIP LOCKED`. Live updates use `LISTEN/NOTIFY`. Vectors use pgvector. *Rejected:* Redis, Kafka, a separate vector database. *Why:* the load is a few jobs a second. A job is enqueued in the same transaction as its data, so there is no outbox and no lost job. One system to run, back up and explain.

**Modular monolith in Go, plus two Python services.** *Why:* the API and the scout pipeline share one data model and deploy together. PyTorch and the LLM tooling are Python-first, so only the ML worker and the assistant are Python.

**Positions keyed by Zobrist hash; evals cached by position.** *Why:* the same positions come up in many games (openings above all). Each one is analysed once, for every player. Lichess's own evaluations are stored in the same cache, so Stockfish never redoes them.

**Two Stockfish pools (bulkhead).** *Why:* a 300-game scout must not slow down the board. The API owns a small interactive pool; the worker owns the batch pool.

**Server-sent events, not WebSockets.** *Why:* updates go one way (server to browser), SSE reconnects by itself and passes through proxies. One bug found: the Next.js proxy gzip-buffered the stream, fixed with `Cache-Control: no-transform` and a test.

## Data and chess logic

**Lichess and Chess.com both stay, plus PGN upload.** Chess.com's public API serves monthly archives. Upload covers every other source.

**Skewer names openings itself.** It uses the positions in lichess-org/chess-openings, not each platform's header. *Why:* one naming scheme for all three sources, and a transposition gets the right name.

**Lichess's thresholds and accuracy formula.** A move is an inaccuracy, mistake or blunder at a winning-chance drop of 0.1, 0.2 or 0.3. *Why:* well known and easy to defend; players already trust them.

**Prep priorities: share × (1 − score), with a Wilson interval.** *Rejected:* hard cut-offs (for example "at least 10 games"). *Why:* with small samples the cut-offs left nothing to show. The ranking always shows something, and the interval says how sure it is.

## Machine learning

**A small SE-ResNet per rating band (585k parameters).** *Why:* it trains in minutes on a laptop GPU (110 ms per step at batch 1024 on MPS), and the int8 file is 0.74 MB, small enough for the browser. Bands are 1100, 1500 and 1900; both players must be inside the band; blitz and rapid only; moves made with less than 30 seconds left are dropped because they are about the clock, not the position.

**Policy over 4096 from-to moves, board mirrored to the side to move, queen promotions only.** *Why:* a simple fixed output that is the same in Python and TypeScript. Under-promotions are rare enough to ignore.

**Split by game, not by position.** *Why:* positions from one game are strongly related. A random split would leak and inflate the numbers.

**Opponent bot: freeze the stem and first 3 blocks, fine-tune the rest, keep it only if it wins.** *Why:* 300 games are about 10,000 moves, too few to train all layers without overfitting. Early stopping and the "beat the base model on held-out games" check mean a bot is never worse than its base. A temperature fitted on held-out moves makes the sampling match how often the player really plays each move.

**Bots stored in Postgres (`bytea`).** *Rejected:* object storage. *Why:* each bot is 0.74 MB. One store, one backup, served with an ETag.

**Mistake themes from puzzle labels.** *Rejected:* triplet loss on hand-made features. *Why:* Lichess puzzle themes are free, human-readable labels for 26 tactics. A multi-label classifier names the pattern in words ("misses forks"), and its 64-dimension embedding still gives nearest neighbours and clusters.

**Theme rates compared with other players, not with puzzles.** First version: compare a player's theme rate with the theme's share of puzzles. On real games this said "misses trapped pieces 22× as often" for a top player. The model flags trapped pieces in 30–40% of every player's mistakes, against 1.4% of puzzles, because game positions are not puzzles. *Now:* lift is measured against other scouted players' mistakes from the same model, and only shown once 300 mistakes from 5 other players exist.

**int8 static quantisation.** *Why:* 3.2× smaller, faster, and it loses at most 0.4 points of move match (see results.md). The check is part of the export, not done by hand.

## Assistant

**The language model narrates; tools give the facts.** *Why:* language models are bad at chess. Every move and number comes from Stockfish, the networks or the database. A validator checks every move in the answer.

**Official Anthropic SDK and a hand-written tool loop.** *Rejected:* LiteLLM and LangGraph. *Why:* one provider, fewer moving parts, a hard step limit, every step logged and streamed, and a loop that is short enough to read. Prompt caching is on, and history is append-only so the cache stays valid.

**Rules router before the model.** *Why:* off-topic questions, prompt-injection patterns and very long inputs are refused without a model call. This is cheaper and cannot be talked around.

**Fake model for tests and CI.** *Why:* no API key is needed to run the tests, and the results are deterministic. The golden-set numbers from the fake model measure the plumbing only, and the results page says so.

**Hybrid retrieval with the position as the strongest signal.** *Why:* text search cannot find an opening from a list of moves; an exact position match (EPD) can, including transpositions. Weighting the position ranker twice in reciprocal rank fusion raised Recall@5 from 0.73 to 0.90.

**Text-to-SQL behind four locks.** sqlglot parse with an allow-list of views, a CTE that scopes every query to the current player, a read-only database role in a read-only transaction, and a 2-second timeout with a 200-row limit. *Why:* the model writes the SQL, so the database must make a bad query harmless.

**Match prep with a human approval step.** The plan is built from the report without a model call, the user approves the sections, and only then are they written (in parallel). *Why:* the user controls what is spent and what the document covers.

## Process

**`main` is not touched by the v2 work.** `main` deploys the live site. All v2 work goes through pull requests into the `v2` branch with CI green, and `v2` reaches `main` through one reviewed pull request.

## v3: preparation workspace (December 2026)

- **Two-stage analysis instead of a deeper first pass.** Depth 12 on every position keeps a 100-game scout near one minute on six engines; only the 40 positions a user studies closely are searched again at depth 18 with several lines. Measured: 2.9% of reported mistakes were not confirmed.
- **Puzzles accept every near-best move.** A position after a mistake often has several winning replies. Calling one of them "the" answer would teach engine preferences, not chess. The margin is Lichess's inaccuracy threshold (0.1).
- **A manifest per report.** An audit found that mistake patterns were computed from all of a player's stored games, whatever the report's filters. Storing the report's game ids is simpler than re-deriving the set from filters later, and it survives new downloads.
- **Opening tree inside the report.** A per-position API would be more flexible, but the tree is small (a few hundred nodes) and keeping it in the snapshot means the explorer can never disagree with the report.
- **Shrinkage for "lines to prepare".** Lines are ranked by reach × (their usual score − shrunk score in the line), with 6 pseudo-games at their usual score and a 5-point floor. Without shrinkage, 2 losses in a rare line ranked above a real weakness over 20 games.
- **Deterministic battle plan.** The plan is computed from the report. The language-model write-up stays optional and separate, so the core works without an API key and every line traces to a count.
- **Recent scouts in the browser only.** A server-side "recently scouted" list would publish who is preparing against whom.
- **Lines are judged against the ratings, not the player's average.** Each tree node stores the sum of Elo-expected scores over its rated games. A line is a target when the player scores clearly below what the opponents' ratings predict there; the player's usual score with that colour is the fallback when under 80% of the line's games are rated. Before this, a line where a player happened to meet stronger opponents looked like a weakness. Overview, the Openings lab and the Battle plan share this one ranking.
- **Enrichment state is part of the API.** A finished scout reports the state of its `scout.deep` and `ml.patterns` jobs, so the UI can say "failed, try again" or "turned off" instead of waiting forever.
- **Study data stays in the browser.** Saved lines, puzzle progress (first try vs later) and "your username" are in localStorage: useful without an account, and nothing about who prepares against whom reaches the server.

## Opponent rehearsal and site design

- Put player selection on `/play`. Keep the report ID in the URL so the practice book uses the report's game sample.
- Show personal model readiness before play. Show the held-out move match when available. A personal model approximates choices, not exact playing strength.
- Start rehearsal games without engine or human-model hints. Analysis stays available through explicit controls.
- Cancel pending replies when the user changes mode or position. A browser regression test fails without this guard.
- Keep up to 50 recent opponents in this browser. Validate stored rows before rendering them.
- Use local system fonts, shared color tokens, and a responsive navigation bar across the site.
- Run browser tests for both platforms at desktop and phone sizes. CI uses bundled Chromium. Local tests can use an installed Chrome.


## Maia-3 as a separate human policy

Keep ResNet as a reproducible baseline. Use the pinned official Maia-3 5M model for the new policy family. Train from human moves and select weights using chronological validation games. Report the untouched future test games separately.

Human simulation never uses Stockfish or an opening book to change the learned policy. Guided ResNet practice remains explicit. Use a separate FP32 ONNX exporter and verify parity before registering a checkpoint.

Do not distribute Maia weights with Git or Docker images. Default Maia model serving to disabled while the weight license and combined deployment obligations need review. See [the implementation notes](maia3.md).
