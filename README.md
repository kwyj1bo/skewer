# Skewer

**Know your opponent before your first move.**

Give Skewer a Lichess or Chess.com username, or a PGN file. A quick report analyzes a selected game sample with Stockfish. A separate job imports the full public archive and trains a personal neural opponent. Study their repertoire, build a battle plan, and rehearse against their learned choices. Every number shows its game sample.

Skewer is for preparation before or after a game. It reads public game archives only and must not be used during a game.

![The practice room with a real trained opponent and the labelled demo coach](docs/screenshots/opponent-practice.png)

## The workspace

A scout produces one report with six views. Each view has its own URL, so you can share or reload it.

- **Overview.** Score by colour with a 95% range, results by rating difference, the findings that pass sample-size checks, opening families to steer into or avoid, errors per 100 moves by phase, clock and conversion numbers with their denominators, and the tactical patterns in their mistakes.
- **Openings lab.** Walk the player's opening tree move by move, as White or as Black. At each position you see their moves (or their opponents' moves), how often each was played, the player's results, a score with its 95% range, and when the move was last played. *Lines to prepare* ranks positions by how often they reach them times how much worse they score there than their opponents' ratings predict (or than their usual score, when ratings are missing), so a line where they only met stronger players is not called a weakness. Scores are shrunk towards that baseline, so two lucky games do not outrank twenty, and gaps under 5 points are left out as noise. From any position you can practise against their real moves, or save the line with a note.
- **Mistakes lab.** Their biggest drops in winning chances, filtered by severity, phase and colour. Each one is searched again deeper (see below); mistakes the deeper search does not confirm are hidden by default. Each card shows the score before and after, what they played, what was better, and how to punish it.
- **Training.** Puzzles from real positions right after their confirmed mistakes. You play the side that could punish the mistake. Every move that keeps nearly the best winning chances counts as correct, not only the engine's first choice. Any other move is checked by a fresh Stockfish search. Hints, the answer, the engine line to step through, a promotion picker, progress per opponent with first-try solves counted separately, and PGN export.
- **Battle plan.** Choose your colour. You get what they will likely play against you, their opening families, lines to aim for and to be careful in, their habits with the numbers behind them, and the puzzles where you have your colour. Add your own username and Skewer scouts your games too, then lists the lines both of you actually reach, with your results and theirs. Lines you saved in the Openings lab appear here and export as PGN. All of it comes from the reports, with no language model. A written plan from the assistant is optional and kept separate.
- **Games.** The exact games behind the report, with filters, links to the originals and PGN export.

| Battle plan | Training |
|---|---|
| ![Battle plan against DrNykterstein](docs/screenshots/plan.png) | ![A puzzle from one of hikaru's mistakes](docs/screenshots/training.png) |

| Mistakes lab | Overview |
|---|---|
| ![Mistakes lab](docs/screenshots/mistakes.png) | ![Overview](docs/screenshots/overview.png) |

Skewer also has:

- **Train, then play a specific opponent.** Choose Maia-3 or the existing ResNet baseline and a time control. The importer retrieves public standard-game history. Maia training replays history, removes duplicate games, and uses chronological training, validation, and test partitions. The practice screen shows import progress, training status, and measured test results. Human simulation samples the learned legal policy without opening overrides or Stockfish corrections. Generic and partial models require an explicit selection. Failures pause play. These models approximate choices, not exact decisions. Maia serving requires operator configuration and a review of the unresolved weight license. See [setup and architecture](docs/maia3.md), [measured comparisons](docs/maia3-results.md), and the [legacy guided-practice reference](docs/opponent-training.md).

- **Opponent desk.** Open `/opponents` to search up to 50 recent reports stored in this browser. Each report has Prepare and Play actions.

![Choose your color and check the personal model before a rehearsal](docs/screenshots/opponent-setup.png)

- **Practice coach and MCP server.** Connect an Anthropic API key beside the board, or use the configured server key. User keys stay in tab memory and request headers. Ask why the last move was bad: the assistant verifies the move and compares engine analysis before and after it. The language model does not calculate chess: it calls tools (Stockfish, the human-move network, the opponent's games, opening references, read-only SQL) and every move in an answer is checked for legality.
- **Watchlist.** Sign in with Lichess and follow players. They are re-scouted daily, and you see what changed.

## How the numbers are made

```mermaid
flowchart LR
    U[Username or PGN] --> F[scout.fetch<br/>new games only]
    F --> P[Replay every game<br/>Zobrist hash per position]
    P --> C{Eval cached?}
    C -- no --> S12[Stockfish depth 12<br/>batch pool]
    C -- yes --> J
    S12 --> J[Judge each move<br/>win-chance drop]
    J --> R[Report snapshot<br/>+ manifest of its games<br/>+ opening tree]
    R --> D[scout.deep<br/>reported mistakes at depth 18<br/>MultiPV 3 after each mistake]
    D --> PZ[Confirmed / refuted<br/>+ puzzles]
    R --> ML[ml.patterns<br/>tactic labels, clusters]
```

1. **Fetch.** Only games newer than the last fetch are downloaded. Lichess games bring Lichess's own evaluations where they exist, which go into the cache.
2. **Score.** Every position is hashed. A position seen in any earlier scout is not searched again. New positions get a depth-12 Stockfish search.
3. **Judge.** A move is a mistake when the mover's winning chances drop by 0.2 and a blunder at 0.3, on Lichess's −1..1 scale (10 and 15 points of win percentage). Reports state how many moves were scored, and a scout fails instead of finishing when fewer than half were.
4. **Report.** The report is a JSON snapshot. Its exact games are stored as a manifest (`scout_games`). Everything added later (mistake patterns, the practice book, puzzles) reads only those games, so a rapid report never mixes in bullet games.
5. **Deep check.** Depth 12 is fast but shallow for strong players. A background job searches the report's mistakes again at depth 18 and keeps only those that still cost at least the mistake threshold. The position after each confirmed mistake becomes a puzzle. Multi-line results are cached by position, depth, line count and engine version.

Statistics: scores carry a 95% Wilson interval. Findings need minimum samples (for example 150 moves in each phase and a 1.5× gap before Skewer says one phase is worse). Numbers from fewer than 10 games are greyed out or labelled *small sample*.

## Measured

On an Apple M5 (10 cores, 24 GB), Stockfish 19, 6 batch engines, depth 12, deep check at depth 18:

| Workload | Result |
|---|---|
| Chess.com, 100 blitz games, no evaluations from the platform | 9,033 positions, 8,676 searched; report in 69 s, deep check and 29 puzzles done at 90 s |
| Lichess, 100 blitz games, most already evaluated by Lichess | 6,597 positions, 18 searched; report in 22 s, deep check done at 45 s |
| Deep check over 5 reports | 174 reported mistakes searched again; 5 (2.9%) not confirmed at depth 18; 98 puzzles |
| Deep check run again | 0 engine searches (multi-line cache) |

Model numbers (human-move networks, int8 export, opening retrieval) are in [docs/results.md](docs/results.md). The [personalization study and final results](docs/personalization-results.md) compare Maia-3 sizes, training-only history, adapters, export costs, and browser checks. Final paired move-match gains range from 5.58 to 16.38 percentage points over generic 5M in five cohorts.

## How it is built

```
apps/web/            Next.js 16, React 19, Tailwind 4, react-chessboard, chess.js, onnxruntime-web
apps/api/            Go 1.26: API and worker, Postgres job queue, Stockfish pools, Lichess and Chess.com clients
services/ml/         Python + PyTorch: Maia-3 and ResNet opponent policies, tactic-theme model, ML worker
services/assistant/  Python + FastAPI: tool-using assistant, opening retrieval, guarded SQL, MCP server
docs/                architecture, decisions, measured results
```

One Postgres database (with pgvector) holds games, positions, evaluations, reports, the job queue, models and vectors. There is no broker. Jobs are claimed with `SELECT … FOR UPDATE SKIP LOCKED`; each claim carries a token, so a worker whose lease expired cannot finish someone else's claim. Every job has a deadline, and a scout whose fetch or analysis job dies is marked failed. Live progress goes from `LISTEN/NOTIFY` to the browser over server-sent events. See [docs/architecture.md](docs/architecture.md) and [docs/decisions.md](docs/decisions.md).

## Run it locally

You need Docker, Go 1.26, Node 24, Stockfish (`brew install stockfish` or your package manager), and for the ML worker and assistant Python 3.12 with [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db
```

```bash
cd apps/api && HTTP_ADDR=127.0.0.1:8088 go run ./cmd/api
```

```bash
cd apps/api && go run ./cmd/worker
```

```bash
cd apps/web && npm install && npm run dev
```

Open http://localhost:3000. The frontend proxies `/api` to `BACKEND_URL` (default `http://127.0.0.1:8088`). The Go worker imports archives and the ML worker trains personal models. Start the ML worker and assistant in separate terminals:

```bash
cd services/ml && MODELS_DIR=models uv run python -m skewer_ml.worker
```

```bash
cd services/assistant && uv run uvicorn skewer_assistant.app:app --port 8090
```

`docker compose up` starts the database, API, workers and assistant together.

### Main settings

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local compose database | Postgres with pgvector |
| `STOCKFISH_PATH` | found on `PATH` | Stockfish binary |
| `BATCH_ENGINES` / `INTERACTIVE_ENGINES` | 4 / 2 | Engine processes in the worker and the API |
| `ANALYSIS_DEPTH` | 12 | Depth for every position of a scout |
| `DEEP_DEPTH` | 18 | Depth of the deep check (0 turns it off) |
| `MAX_GAMES_PER_SCOUT` | 300 | Upper bound on games per scout |
| `LICHESS_TOKEN` | empty | Optional, raises Lichess rate limits |
| `ANTHROPIC_API_KEY` | empty | The assistant uses Claude when set, a deterministic fake model otherwise |

## Tests

```bash
cd apps/api && TEST_DATABASE_URL="postgres://skewer:skewer@localhost:5432/skewer?sslmode=disable" go test -race ./...
```

```bash
cd apps/web && npm run typecheck && npm run lint && npm test && npm run build
npx playwright install chromium
npm run test:e2e
```

To use an installed Chrome instead, run `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e`.

```bash
cd services/ml && TEST_DATABASE_URL=postgres://skewer:skewer@localhost:5432/skewer uv run pytest -q
```

```bash
cd services/assistant && uv run pytest -q
```

Browser tests cover both platforms, player selection, color selection, hidden hints, failure recovery, and cancelled bot replies on desktop and mobile. Tests use fixtures and fakes for Lichess, Chess.com and the language model; the deep check is tested with a fake engine. CI runs all four suites on every pull request.

## Known limitations

- Depth 12 for every position, then depth 18 for the reported mistakes only. Statistics such as accuracy and errors per 100 moves still rest on depth 12.
- Forced mates count as ±10 pawns, as on Lichess, so missing a faster mate while still winning is not a mistake.
- Opening trees go 8 moves deep and keep lines from 2 or more games.
- Puzzles are one move deep. The engine line that follows is shown, not played out move by move against you.
- Puzzle difficulty is a rough label from the number of winning moves and whether the best one is forcing, not a rating.
- Chess.com ratings are mapped to Lichess-like ratings with a fixed +300 to pick the bot's base model. This is approximate.

## Licences of data and libraries

- Games: Lichess API and database (CC0), Chess.com public API.
- Opening names: [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0). Opening text: Wikibooks Chess Opening Theory (CC BY-SA 4.0), see `services/assistant/corpus/README.md`.
- Puzzles for the tactic model: Lichess puzzle database (CC0).
- Browser libraries: react-chessboard (MIT), chess.js (BSD-2), onnxruntime-web (MIT). Stockfish (GPL-3) runs as a separate server process. Maia-3 source is AGPL-3.0. Its weight license needs clarification before public model distribution. See [licensing and deployment](docs/maia3.md#licensing-and-deployment-boundary).
