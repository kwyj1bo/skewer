-- Skewer schema v1.
-- Normalised core (players, games, positions, moves, evals) plus a
-- denormalised read model (scouts.report) and a Postgres job queue.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE players (
    id              BIGSERIAL PRIMARY KEY,
    platform        TEXT NOT NULL CHECK (platform IN ('lichess', 'chesscom', 'upload')),
    username        TEXT NOT NULL,
    username_key    TEXT NOT NULL,             -- lower-cased, for lookups
    ratings         JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, username_key)
);

-- Incremental-fetch watermark per player and time class. Kept per time
-- class so fetching blitz games never hides rapid games played meanwhile.
CREATE TABLE player_fetches (
    player_id      BIGINT NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    time_class     TEXT NOT NULL,
    newest_game_at TIMESTAMPTZ,
    fetched_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (player_id, time_class)
);

CREATE TABLE games (
    id            BIGSERIAL PRIMARY KEY,
    platform      TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    url           TEXT NOT NULL DEFAULT '',
    rated         BOOLEAN NOT NULL,
    time_class    TEXT NOT NULL,
    time_control  TEXT NOT NULL DEFAULT '',
    played_at     TIMESTAMPTZ NOT NULL,
    white_id      BIGINT NOT NULL REFERENCES players(id),
    black_id      BIGINT NOT NULL REFERENCES players(id),
    white_rating  INT NOT NULL DEFAULT 0,
    black_rating  INT NOT NULL DEFAULT 0,
    result        TEXT NOT NULL CHECK (result IN ('1-0', '0-1', '1/2-1/2')),
    termination   TEXT NOT NULL DEFAULT '',
    eco           TEXT NOT NULL,
    opening       TEXT NOT NULL,
    plies         INT NOT NULL,
    moves_san     TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, external_id)              -- makes ingestion idempotent
);
CREATE INDEX games_white_idx ON games (white_id, played_at DESC);
CREATE INDEX games_black_idx ON games (black_id, played_at DESC);

-- One row per distinct position, keyed by Zobrist hash.
CREATE TABLE positions (
    hash BIGINT PRIMARY KEY,
    fen  TEXT NOT NULL                          -- normalised: no move counters
);

CREATE TABLE game_moves (
    game_id     BIGINT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    ply         SMALLINT NOT NULL,
    hash_before BIGINT NOT NULL,
    hash_after  BIGINT NOT NULL,
    move_uci    TEXT NOT NULL,
    move_san    TEXT NOT NULL,
    white_moved BOOLEAN NOT NULL,
    mover_id    BIGINT NOT NULL,
    clock_cs    INT,                            -- mover's clock after the move
    phase       TEXT NOT NULL,
    PRIMARY KEY (game_id, ply)
);
-- "What does this player play in this position?"
CREATE INDEX game_moves_mover_pos_idx ON game_moves (mover_id, hash_before);
CREATE INDEX game_moves_hash_after_idx ON game_moves (hash_after);

-- Eval cache shared by every user. Evals never go stale for a given depth,
-- so the only update is replacing a shallower eval with a deeper one.
CREATE TABLE evals (
    hash       BIGINT PRIMARY KEY,
    depth      SMALLINT NOT NULL,
    cp         INT NOT NULL,                    -- White's view, mates clamped
    mate       INT,
    best_move  TEXT,
    pv         TEXT,
    source     TEXT NOT NULL CHECK (source IN ('stockfish', 'lichess')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Judged moves (inaccuracy and worse) for every analysed game.
CREATE TABLE mistakes (
    game_id     BIGINT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    ply         SMALLINT NOT NULL,
    mover_id    BIGINT NOT NULL,
    hash_before BIGINT NOT NULL,
    judgement   TEXT NOT NULL CHECK (judgement IN ('inaccuracy', 'mistake', 'blunder')),
    win_drop    REAL NOT NULL,
    played_uci  TEXT NOT NULL,
    best_uci    TEXT,
    phase       TEXT NOT NULL,
    clock_cs    INT,
    PRIMARY KEY (game_id, ply)
);
CREATE INDEX mistakes_mover_idx ON mistakes (mover_id, judgement);

CREATE TABLE users (
    id               BIGSERIAL PRIMARY KEY,
    lichess_id       TEXT NOT NULL UNIQUE,
    lichess_username TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE sessions (
    id_hash    BYTEA PRIMARY KEY,               -- sha256 of the cookie value
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE oauth_states (
    state      TEXT PRIMARY KEY,
    verifier   TEXT NOT NULL,
    return_to  TEXT NOT NULL DEFAULT '/',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE scouts (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    player_id   BIGINT NOT NULL REFERENCES players(id),
    time_class  TEXT NOT NULL,
    max_games   INT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'fetching', 'analysing', 'done', 'failed')),
    progress    REAL NOT NULL DEFAULT 0,
    message     TEXT NOT NULL DEFAULT '',
    error       TEXT,
    games_up_to TIMESTAMPTZ,
    report      JSONB,
    user_id     BIGINT REFERENCES users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX scouts_lookup_idx ON scouts (player_id, time_class, max_games, created_at DESC);

-- Job queue: workers claim rows with FOR UPDATE SKIP LOCKED.
CREATE TABLE jobs (
    id           BIGSERIAL PRIMARY KEY,
    kind         TEXT NOT NULL,
    payload      JSONB NOT NULL DEFAULT '{}',
    status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'dead')),
    priority     SMALLINT NOT NULL DEFAULT 100,  -- lower runs first
    attempts     INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 5,
    run_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_until TIMESTAMPTZ,
    locked_by    TEXT,
    last_error   TEXT,
    dedupe_key   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX jobs_ready_idx ON jobs (priority, run_after, id) WHERE status = 'queued';
CREATE INDEX jobs_running_idx ON jobs (locked_until) WHERE status = 'running';
-- At most one live job per dedupe key.
CREATE UNIQUE INDEX jobs_dedupe_idx ON jobs (dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued', 'running');
