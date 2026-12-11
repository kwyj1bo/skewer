# Skewer

Skewer helps you prepare for a chess opponent. Give it a Lichess or Chess.com username, or upload PGN files. Skewer reads the player's games and builds a report: what they open with, where they score badly, what mistakes they make and which tactics they miss. Then you can practise against a bot that was trained on their moves.

![Practising against a bot trained on M4rpheus's games](docs/screenshots/play.png)

## What it does

- **Scout report.** Openings by colour, with scores and a confidence range. Mistakes and blunders found with Stockfish, by game phase. Prep priorities ranked by how often a line comes up and how badly the player scores in it. The report streams in while the games are analysed.
- **Practice board.** Click any position in the report and play it out. The other side plays the opponent's own book moves from their games, then a bot.
- **Opponent bot.** After every scout, Skewer downloads up to 2,000 of the player's games and fine-tunes a human-move network on their moves in the background. The practice board shows the time left. The bot runs in the browser. Stockfish checks its likely moves, and it makes mistakes about as often as the player does in each phase.
- **Human view.** For any position, the moves a 1100, 1500 or 1900 player is likely to play, next to Stockfish's best move.
- **Mistake patterns.** A network trained on 600,000 Lichess puzzles names the tactic behind each mistake (fork, pin, back-rank mate). Similar mistakes are grouped together.
- **Assistant.** Ask questions about the position or the opponent. The language model does not play chess. It calls tools (Stockfish, the human-move network, the opponent's games, opening references, read-only SQL) and explains what they return. Every move in an answer is checked for legality.
- **Match prep.** An agent writes a preparation document. You approve the plan first, then sections are written in parallel and checked.
- **Watchlist.** Sign in with Lichess and follow players. They are re-scouted once a day, and you see what changed.
- **MCP server.** The same read-only tools are available to any MCP client.

## Screenshots

| Scout report | Patterns in their mistakes |
|---|---|
| ![Scout report for M4rpheus](docs/screenshots/report.png) | ![Tactics the player missed and allowed](docs/screenshots/report-patterns.png) |

| Home | Bot training in the background |
|---|---|
| ![Home page](docs/screenshots/home.png) | ![Bot panel with the time left](docs/screenshots/bot-training.png) |

## How it is built

```
frontend/   Next.js 16, react-chessboard, chess.js, onnxruntime-web
backend/    Go 1.26: API, worker, Postgres queue, Stockfish pools, Lichess and Chess.com clients
ml/         Python + PyTorch: data pipeline, human-move networks, opponent bots, theme model, ML worker
assistant/  Python + FastAPI: tool-using assistant, opening retrieval, guarded SQL, prep agent, MCP server
```

One Postgres database (with pgvector) holds the games, the positions, the job queue, the models and the vectors. There is no broker: jobs use `SELECT … FOR UPDATE SKIP LOCKED`, and live updates use `LISTEN/NOTIFY`. See [docs/architecture.md](docs/architecture.md).

## Run it locally

You need Docker, Go 1.26, Node 24, Python 3.12 with [uv](https://docs.astral.sh/uv/), and Stockfish.

```bash
docker compose up -d db
```

```bash
cd backend && HTTP_ADDR=127.0.0.1:8088 go run ./cmd/api
```

```bash
cd backend && go run ./cmd/worker
```

```bash
cd ml && MODELS_DIR=models uv run python -m skewer_ml.worker
```

```bash
cd assistant && uv run uvicorn skewer_assistant.app:app --port 8090
```

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:3000. You can also start the database, API, workers and assistant together with `docker compose up`; the frontend still runs with `npm run dev`.

The assistant uses Claude when `ANTHROPIC_API_KEY` is set. Without a key, a deterministic fake model answers. Tests and CI use the fake model.

## Tests

```bash
cd backend && TEST_DATABASE_URL="postgres://skewer:skewer@localhost:5432/skewer?sslmode=disable" go test -race ./...
```

```bash
cd ml && uv run pytest -q
```

```bash
cd assistant && uv run pytest -q && uv run python -m skewer_assistant.evaluate
```

```bash
cd frontend && npm test && npm run build
```

CI runs all four on every pull request.

## Results

Measured numbers, each with the command that produces it, are in [docs/results.md](docs/results.md). In short:

- The band networks predict the human move in 41% of test positions; Stockfish's best move matches 34–38%.
- int8 ONNX models are 0.74 MB, 3.2× smaller than fp32, and lose at most 0.4 points of move match.
- Opening retrieval: Recall@5 rises from 0.50 (BM25) to 0.90 (hybrid with position matching) on a hand-written test set.

## Documents

- [docs/architecture.md](docs/architecture.md): components, data flow, data model, reliability
- [docs/decisions.md](docs/decisions.md): the main design choices and why
- [docs/results.md](docs/results.md): evaluation numbers

## Licences of data and libraries

- Games: Lichess API and database (CC0), Chess.com public API.
- Opening names: [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0). Opening text: Wikibooks Chess Opening Theory (CC BY-SA 4.0), see `assistant/corpus/README.md`.
- Puzzles: Lichess puzzle database (CC0).
- Board and engine libraries were picked to avoid GPL code in the browser: react-chessboard (MIT), chess.js (BSD-2), onnxruntime-web (MIT). Stockfish (GPL-3) runs only as a separate server process.
