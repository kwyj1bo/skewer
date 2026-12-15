# Architecture

Skewer is a modular monolith on one Postgres database. Two extra services exist only where a different runtime is needed: the ML worker (PyTorch) and the assistant (Python LLM tooling).

## Components

```mermaid
flowchart TB
    B[Browser<br/>Next.js, board, onnxruntime-web<br/>human-move and bot models] -->|/api| API[Go API<br/>auth, rate limits, scouts, SSE,<br/>interactive Stockfish pool]
    B -->|/assistant| AS[Assistant: FastAPI<br/>tool loop, RAG, guarded SQL, prep agent]
    MCPc[MCP clients] --> MCP[MCP server, stdio<br/>7 read-only tools]

    API --> PG[(Postgres 16 + pgvector<br/>games, positions, evals, reports,<br/>job queue, models, vectors)]
    W[Go worker<br/>fetch, analyse, watchlist scheduler<br/>batch Stockfish pool] --> PG
    MW[ML worker: Python<br/>bot fine-tuning, mistake patterns] --> PG
    AS --> PG
    AS --> API
    MCP --> PG
    MCP --> API
    W --> LI[Lichess API]
    W --> CC[Chess.com API]
    AS --> LLM[Claude API<br/>or a fake model in tests]

    subgraph Offline
        D[Lichess game and puzzle dumps] --> ETL[ETL to Parquet] --> T[Training, PyTorch MPS] --> REG[services/ml/models + registry.json<br/>int8 ONNX in frontend/public/models]
    end
```

| Part | Language | Job |
|---|---|---|
| `apps/api/cmd/api` | Go | HTTP API, Lichess OAuth (PKCE), SSE, rate limits, interactive engine analysis |
| `apps/api/cmd/worker` | Go | Runs `scout.*` and `watch.*` jobs, the daily watchlist scheduler, the batch engine pool |
| `services/ml/` worker | Python | Runs `ml.bot` and `ml.patterns` jobs (`bot.fetch` runs in the Go worker first) |
| `services/assistant/` | Python | Chat assistant, opening retrieval, text-to-SQL, match prep, MCP server |
| `apps/web/` | TypeScript | Scout form, live report, practice board, bots and the human view in the browser |

There is no message broker. The queue is a Postgres table, and live updates go through `LISTEN/NOTIFY`.

## The scout pipeline

```mermaid
flowchart LR
    R[POST /api/scouts] --> D{Same scout<br/>recently?}
    D -- yes --> OLD[Return the existing scout]
    D -- no --> F[scout.fetch<br/>new games only]
    F --> P[Replay games<br/>Zobrist hash per position]
    P --> C{Eval in cache?<br/>Lichess or Stockfish}
    C -- yes --> M[Mark mistakes<br/>win-chance drop]
    C -- no --> E[Batch Stockfish pool] --> M
    M --> S[Report snapshot<br/>openings, phases, priorities]
    S --> N[NOTIFY → SSE to the browser]
    S --> ML[ml.patterns job<br/>themes, embeddings, clusters]
    ML --> N
```

1. **Fetch.** The worker gets only games newer than the last fetch for that player (`player_fetches`). Lichess games come with Lichess's own evaluations where they exist; these go into the eval cache, so Stockfish does not analyse them again.
2. **Positions.** Every game is replayed. Each position gets a Zobrist hash. The same position in many games is stored and analysed once.
3. **Engine.** Positions with no cached eval go to the batch Stockfish pool. Results go into `evals` (cache-aside), keyed by position hash.
4. **Mistakes.** A move is an inaccuracy, mistake or blunder when the mover's winning chance drops by 0.1, 0.2 or 0.3 (Lichess's thresholds). Accuracy uses Lichess's published formula.
5. **Report.** Openings are named by Skewer from the lichess-org/chess-openings positions, so Lichess, Chess.com and uploaded games use one naming scheme and transpositions match. Prep priorities are ranked by how often a line occurs times how badly the player scores, with a Wilson interval as the confidence label. The report is stored as a JSON snapshot on the scout row.
6. **Patterns.** The ML worker labels each mistake with tactical themes, stores a 64-dimension embedding in pgvector (HNSW, cosine), groups the mistakes with KMeans (k chosen by silhouette; HDBSCAN found no usable structure on real data) and writes the result into the report. Theme decisions use per-theme thresholds calibrated on held-out puzzles.

Each step reports progress with `pg_notify`. The API listens and sends Server-Sent Events to the browser, so the report fills in while the games are analysed.

## Data model (main tables)

| Table | Holds |
|---|---|
| `players`, `player_fetches` | Lichess, Chess.com and upload players; the last fetch per player |
| `games`, `game_moves` | Normalised games; one row per move with the position hash before and after |
| `positions`, `evals` | Positions by Zobrist hash; the eval cache (source `stockfish` or `lichess`) |
| `mistakes` | Each judged move with its win-chance drop and phase |
| `scouts` | Scout requests, status, progress and the report snapshot (JSONB) |
| `jobs` | The queue: kind, payload, attempts, `run_after`, dedupe key, status (`queued`, `running`, `done`, `dead`) |
| `bot_models` | Opponent bots: int8 ONNX bytes, temperature, metrics |
| `mistake_embeddings` | pgvector embeddings, theme probabilities and cluster per mistake |
| `users`, `sessions`, `oauth_states` | Lichess sign-in; session tokens are stored as SHA-256 hashes |
| `assistant_threads`, `prep_docs` | Assistant history (append-only) and match-prep documents |
| `watchlist`, `notifications`, `scheduler_runs` | Followed players, what-changed notes, one scheduler run per day |

Migrations are plain SQL files in `apps/api/internal/db/migrations`, applied in order at start-up.

## The queue

- Workers take jobs with `SELECT … FOR UPDATE SKIP LOCKED`, so many workers never take the same job.
- A job is enqueued in the same transaction as the data it works on, so no outbox is needed.
- A failed job is retried with exponential backoff and jitter. After `max_attempts` it becomes `dead` and keeps its last error.
- A dedupe key stops the same work from being queued twice. All writes are upserts, so running a job again is safe.
- A worker that stops (deploy, crash) gives its jobs back: their lock expires and another worker takes them.
- Load shedding: when too many `scout.*` jobs wait, new scouts get HTTP 503 with `Retry-After`.

## Reliability

| Risk | What Skewer does |
|---|---|
| Lichess or Chess.com is slow or down | Timeout per attempt; retries with backoff and full jitter; `Retry-After` on 429; a circuit breaker per upstream |
| Long batch analysis starves the board | Two Stockfish pools (bulkhead): a small interactive pool in the API, a batch pool in the worker |
| Many users ask for the same position | LRU cache plus singleflight on `/api/analyse` |
| Abuse | Token buckets per user or IP: one for all API requests, a stricter one for new scouts, and one in the assistant |
| Crash during a job | The job lock expires and another worker retries it; upserts make it safe |
| Shutdown | Graceful: the HTTP server drains, workers finish or hand back their current job |
| Bad upload | 5 MB body limit; games that do not parse are skipped |

## Machine learning

Maia-3 is an optional second human-policy family. Its full pipeline, inputs, export path, and license boundary are documented in [maia3.md](maia3.md). Practice defaults to pure human-policy sampling. The older Stockfish quality calibration applies only to explicitly selected guided ResNet practice.

- **Human-move networks.** SE-ResNet, 6 blocks × 64 channels, 585k parameters. Input: 12 piece planes plus castling and en passant, mirrored so the side to move is always "white". Output: 4096 from-to move logits and win/draw/loss. One network per rating band (1100, 1500, 1900), trained on 4 million Lichess positions each.
- **Serving.** Static int8 quantisation to ONNX (0.74 MB). The browser runs it with onnxruntime-web. The Python services run the same ONNX file. A shared fixture checks that the TypeScript and Python encoders give the same input.
- **Opponent bots.** Started by default when a scout finishes (unless the player got a bot in the last 7 days). The bot API returns an estimate of the time left (`etaSeconds`) from measured download and training rates. `bot.fetch` (Go worker) downloads up to 2,000 of the player's games in the time class, then queues `ml.bot`. Copy the band network for the player's rating, freeze the stem and the first 3 blocks, fine-tune on the player's moves, stop early on held-out games, keep the result only if it beats the base network, fit a temperature. Stored in `bot_models` and served to the browser as ONNX.
- **Themes.** A 26-theme multi-label classifier on the 1500-band trunk, trained on 600,000 Lichess puzzles, with a 64-dimension embedding for nearest-neighbour search.

Numbers are in [results.md](results.md).

## The assistant

```mermaid
flowchart LR
    Q[Question] --> G[Rules router<br/>length, off-topic, injection]
    G -- refuse --> X[Fixed reply, no model call]
    G -- chess --> L[Tool loop<br/>max steps, every step streamed]
    L --> T[Tools: position facts, Stockfish,<br/>human eval, play moves, opponent moves,<br/>report, similar mistakes, openings, SQL]
    T --> L
    L --> V{Validator<br/>is every move legal or from a tool?}
    V -- no, once --> L
    V -- yes --> A[Answer over SSE]
```

- **The model narrates; tools decide.** Every chess fact comes from a tool. The validator checks every move in the answer against the positions the tools reached. A failed answer is sent back once, then flagged.
- **Opening retrieval.** 4,310 passages. Three rankers (exact position match by EPD, BM25, LSA vectors) fused with weighted reciprocal rank fusion. Answers cite the passage URL.
- **Text-to-SQL.** The model writes one `SELECT`. Skewer parses it with sqlglot, allows only known views scoped to the current player through a CTE, and runs it as a read-only role in a read-only transaction with a 2-second timeout and a 200-row limit.
- **Match prep.** A plan is built from the report without a model call. The user approves sections. The sections are written in parallel, validated and stored in `prep_docs`.
- **Model.** Claude through the official Anthropic SDK, with prompt caching and strict tool schemas. With no API key, a deterministic fake model runs, which is what tests and CI use.
- **MCP.** A stdio MCP server exposes 7 read-only tools. It uses the Go API and the database, like the assistant.

## Observability

- Structured JSON logs (Go `slog`, Python `logging`) with a request id on every API log line.
- Prometheus metrics on `/metrics` (API) and on the worker's metrics port: HTTP requests and latency, rate-limited requests, job duration and outcome, queue depth, engine search time, eval-cache hits, breaker state and games ingested.
- `/healthz` (process is up) and `/readyz` (database reachable).

## Deployment

`docker-compose.yml` runs Postgres (pgvector), the API, the Go worker, the ML worker and the assistant. The frontend deploys to Vercel and proxies `/api` and `/assistant` to the back end. The API scales out behind a load balancer because sessions and queue state live in Postgres. Workers scale by running more copies.

## The deep check and puzzles

`scout.deep` is queued in the same transaction that finishes a report. It reads the report's mistakes and, for each one:

1. searches the position before the move (1 line) and the position after it (3 lines) at `DEEP_DEPTH` (18);
2. re-judges the move from those two searches. If the mover's winning chances drop by less than the mistake threshold, the mistake is listed under `deep.refuted` and the Mistakes lab hides it by default;
3. for a confirmed mistake whose best reply leaves the other side clearly better (winning chances ≥ 0.3), builds a puzzle from the position after the move. Every line within 0.1 winning chances of the best is a solution; lines further away are kept as "lets them off" feedback. In the browser, any other move is judged by a fresh search with the same margin.

Results are written with `jsonb_set(report, '{deep}', …)`, so the job never overwrites the `patterns` key that the ML worker writes. Multi-line results are cached in `position_lines`, keyed by position hash, depth, number of lines and the engine name read from the UCI handshake: a deeper search or a new Stockfish version never reuses an answer computed under other settings.

## Report manifest and opening tree

`scout_games` lists the exact games behind each report. Patterns, the practice book (`/api/players/{id}/moves?scout=`) and the Games view read only those games. `report.tree` holds the player's opening tree per colour (16 plies, lines from 2+ games, W/D/L from the player's side, newest date and example game ids per node). The Openings lab and Battle plan work from it in the browser, so they need no extra requests and always agree with the report.

## Queue safety

Each claim gets a fresh `claim` token. Heartbeats, completion, retry, requeue and dead-lettering are conditional on `(id, claim, status = 'running')`; a worker that lost its lease stops its handler and cannot change the new claim. Each job has a deadline (30 minutes, `scout.deep` 10). When `scout.fetch` or `scout.analyse` is dead-lettered, the scout is marked failed. `run_after` is set from the database clock, the same clock the claim query compares with.
